#
# Handle processing plugins
#
import tomllib as toml
import traceback

from pathlib import Path
from types import ModuleType
from typing import (
    Any,
    Literal,
    Optional,
    Sequence,
    Set,
)

from pydantic import BaseModel

from qgis.core import QgsApplication, QgsProcessingProvider

from .. import logger
from ..condition import assert_not_none

BuiltinProviderSet = Set[Literal["grass", "otb"]]


class ProcessesConfig(BaseModel):
    # List of unexposed providers
    discard: list[str] = []
    styles: Optional[dict[str, dict[str, Path]]] = None


#
# Default styles for processing outputs
#
# Since QGIS 4.4, the default styles are handled by the
# QgsProcessingDefaultStyleRegistry (C++) which replace
# the python 'RenderingStyles' from the processing plugin.
#


def set_default_output_style(algorithm_id: str, output_name: str, qmlpath: Path | str):
    """Set the default style for an algorithm output"""
    reg = assert_not_none(QgsApplication.processingRegistry())
    if hasattr(reg, "defaultStyleRegistry"):
        styles = assert_not_none(reg.defaultStyleRegistry())
        styles.setDefaultStyleForOutput(algorithm_id, output_name, str(qmlpath))
    else:
        # QGIS < 4.4
        from processing.core.Processing import RenderingStyles

        RenderingStyles.styles.setdefault(algorithm_id, {})[output_name] = str(qmlpath)


def default_output_style(algorithm_id: str, output_name: str) -> Optional[str]:
    """Return the default style (qml path) for an algorithm output

    Return None if no style is defined
    """
    reg = assert_not_none(QgsApplication.processingRegistry())
    if hasattr(reg, "defaultStyleRegistry"):
        styles = assert_not_none(reg.defaultStyleRegistry())
        style = styles.defaultStyleForOutput(algorithm_id, output_name)
    else:
        # QGIS < 4.4
        from processing.core.Processing import RenderingStyles

        style = RenderingStyles.getStyle(algorithm_id, output_name)
    return style or None


class ProcessesLoader:
    def __init__(self, providers: list[str]):
        self._discard: set[str] = set()
        self._providers = providers
        self._register = False

        reg = assert_not_none(QgsApplication.processingRegistry())
        reg.providerAdded.connect(self._registerProvider)

        # Note: the 'model' and 'script' providers are registered when initializing
        # QGIS processing;

    def load_builtin_providers(self, extras: BuiltinProviderSet) -> Sequence[QgsProcessingProvider]:
        #
        # Load builtins providers
        # From /usr/share/qgis/python/plugins/processing/core/Processing.py
        #
        self._register = False
        reg = assert_not_none(QgsApplication.processingRegistry())

        def _load_builtin(n: str) -> Optional[QgsProcessingProvider]:
            p = None
            try:
                match n:
                    case "grass":
                        logger.info("Registering builtin GRASS provider")
                        from grassprovider.Grass7AlgorithmProvider import Grass7AlgorithmProvider

                        p = Grass7AlgorithmProvider()
                        reg.addProvider(p)
                    case "otb":
                        logger.info("Registering builtin OTB provider")
                        from otbprovider.OtbAlgorithmProvider import OtbAlgorithmProvider

                        p = OtbAlgorithmProvider()
                        reg.addProvider(p)
            except Exception:
                # Do not fail
                logger.error(traceback.format_exc())

            return p

        return tuple(filter(None, (_load_builtin(n) for n in extras)))

    def __del__(self):
        # Ensure proper disconnection from QT slot
        reg = QgsApplication.processingRegistry()
        reg.providerAdded.disconnect(self._registerProvider)

    def _registerProvider(self, id_: str):
        """Called when a provider is added
        to the registry
        """
        if self._register and id_ not in self._discard:
            logger.info("* Registering processing provider: %s", id_)
            self._providers.append(id_)

    def read_configuration(self, path: Path):
        """Read processes configuration as toml file"""
        path = path.joinpath("processes.toml")
        if not path.exists():
            return

        logger.info("Reading processes configuration file in %s", path)

        with path.open() as fp:
            conf = ProcessesConfig.model_validate(toml.loads(fp.read()))
            self._discard.update(conf.discard)

        if conf.styles:
            # Load styles for processing output
            for alg, keys in conf.styles.items():
                for key, qmlpath in keys.items():
                    qml = path.parent.joinpath(qmlpath)
                    if qml.exists():
                        set_default_output_style(alg, key, qml)
                    else:
                        logger.warning("Style file not found:  %s", qml)

    def init_processing(self, package: ModuleType) -> Any:
        """Initialize processing plugin"""
        self._register = True
        try:
            # module __file__ may be None
            if package.__file__ is not None:
                path = Path(package.__file__).parent
                self.read_configuration(path)
            init = package.classFactory(None)
            init.initProcessing()
        finally:
            self._register = False
        return init
