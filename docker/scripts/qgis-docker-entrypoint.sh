#!/bin/bash

set -e

export QGIS_HOME=$HOME

#
# Copy Qgis configuration into the container so that
# multiple instances don't mess with the same config
#
copy_qgis_configuration() {
    mkdir -p $HOME/profiles/default
    QGIS_CUSTOM_CONFIG_PATH=${QGIS_CUSTOM_CONFIG_PATH:-$QGIS_OPTIONS_PATH}
    if [[ -n $QGIS_CUSTOM_CONFIG_PATH ]]; then
        echo "Copying Qgis configuration: $QGIS_CUSTOM_CONFIG_PATH"
        # Create config path as default profiles
        cp -RL $QGIS_CUSTOM_CONFIG_PATH/* $HOME/profiles/default/
    fi
    # Qgis initialization rely on this
    export QGIS_CUSTOM_CONFIG_PATH=$HOME
    export QGIS_OPTIONS_PATH=$HOME

    # Create plugin dir
    mkdir -p $QGIS_PLUGINPATH
}

#
# Check if a directory is writable
#
check_writable() {
    # Check if HOME is writable
    local path=$1
    if [[ ! -w $path ]]; then
        echo "ERROR: $path must be writable for user:group $CONF_USER"
        echo "ERROR: You should consider the '--user' Docker option"
        exit 1
    fi
}

#
# Set QGIS cache directories
#
create_qgis_cache_directories() {
    if [[ -z $QGIS_SERVER_CACHE_DIRECTORY ]]; then
        mkdir -p $QJAZZ_VOLUME/cache
        export QGIS_SERVER_CACHE_DIRECTORY=$QJAZZ_VOLUME/cache
    fi
    echo "QGIS_SERVER_CACHE_DIRECTORY set to: $QGIS_SERVER_CACHE_DIRECTORY"
    check_writable $QGIS_SERVER_CACHE_DIRECTORY

    if [[ -z $QGIS_NETWORK_CACHE_DIRECTORY ]]; then
        # Set the network cache location (default to ~/.cache/QGIS/QGIS3)
        mkdir -p $QJAZZ_VOLUME/.cache
        export QGIS_NETWORK_CACHE_DIRECTORY=$QJAZZ_VOLUME/.cache
    fi
    echo "QGIS_NETWORK_CACHE_DIRECTORY set to: $QGIS_NETWORK_CACHE_DIRECTORY"
    check_writable $QGIS_NETWORK_CACHE_DIRECTORY
}

# Check for uid (running with --user)
CONF_USER=$UID:$(id -g)

if [[ "$CONF_USER" =~ ^root:? ]] || [[ "$CONF_USER" =~ ^0:? ]]; then
    echo "Cannot run as root !"
    exit 1 
fi


if [[ "$(id -g)" == "0" ]]; then
    echo "SECURITY WARNING: running as group 'root'"
fi

# Check if HOME is available
if [[ ! -d $HOME ]]; then
    echo "ERROR: Qgis require a HOME directory (default to $HOME)"
    echo "ERROR: You must mount the corresponding volume directory"
    exit 1
fi
# Check if HOME is writable
check_writable $HOME

CONF_DISPLAY_XVFB=${CONF_DISPLAY_XVFB:-OFF}
#
# Set up xvfb
# https://www.x.org/archive/X11R7.6/doc/man/man1/Xvfb.1.xhtml
# see https://www.x.org/archive/X11R7.6/doc/man/man1/Xserver.1.xhtml
#
if [[ "$CONF_DISPLAY_XVFB" == "ON" ]]; then
 if [ -f /tmp/.X99-lock ]; then
     echo "ERROR: An existing lock file will prevent Xvfb to start"
     echo "If you expect restarting the container with '--user' option"
     echo "consider mounting /tmp with option '--tmpfs /tmp'"
     exit 1
 fi

 XVFB_DEFAULT_ARGS="-screen 0 1024x768x24 -ac +extension GLX +render -noreset"
 XVFB_ARGS=${CONF_XVFB_ARGS:-":99 $XVFB_DEFAULT_ARGS"}

 # RUN Xvfb in the background
 echo "Running Xvfb"
 nohup /usr/bin/Xvfb $XVFB_ARGS >/tmp/xvfb.log 2>&1 &
 export DISPLAY=":99"
fi

echo "Running as user $(id -u ):$(id -g)"

copy_qgis_configuration
create_qgis_cache_directories

exec $@

