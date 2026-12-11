# Changelog

<!--
All notable changes to this project will be documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/), and this project adheres to [Semantic Versioning](https://semver.org/).
-->

## Unreleased

* [qjazz-map] Relax case constraint on Content-Type value

## [0.11.2]

* [qjazz-cache] Ensure unicity of the cache key
* [qjazz-cache] Use ProtocolHandler computed etag for checking modified
  QGIS project file
* [qjazz-rpc] Return 503 on UnreadableResource error
* [qjazz-cache] Fix: keep pinned state when updating

## [0.11.1]

* Fix supports for QGIS 4.4
* [qjazz-rpc] Support gzip compressed QGIS request response

## 0.11.0

* [qjazz-rpc] Configure the temp root directory for workers
* [qjazz-rpc] Implement adaptative control of the number of workers
* [qjazz-rpc] Add a max life cycle counter to workers
* [qjazz-server] Use per worker flushable TMPDIR

## 0.10.0

* [qjazz-processes] Add support for QgsProcessingParamaterArea
* [qjazz-processes] Fix ParameterEnum default value(s)"
* [qjazz-processes] Fix static crs in ParameterCoordinateOperation
* [qjazz-processes] Handle command exceptions and timeout
* [qjazz-processes] Fix query of scheduled (delayed) tasks
* [qjazz-processes] Fix geometry validation against GeoJson model
* [qjazz-processes] Convert intersect rect into project's crs in 
  ParameterFeatureSource
* [qjazz-processes] Fix ParameterMeshDatasetGroups schema
* [qjazz-processes] Fix ParameterDateTime default
* [qjazz-processes] Fix literal ParameterRange validation
* [qjazz-processes] Fix store links and return 404 on missing object
* [qjazz-processes] Support OGC exception types
* [qjazz-processes] Handle post-run 'request' when job validation fail
* [qjazz-processes] Fix job's expiration time"
* [qjazz-processes] Fix race conditions in worker process cache
* [qjazz-processes] Fix storage 'Content-Type' header
* [qjazz-processes] Fix GeoJSON schema
* [qjazz-processes] Fix error 500 with RequireStore processes
* [qjazz-processes] Fix race condition between Celery and task registration
* [qjazz-processes] QGIS parameter validation error now returns error 400
* [qjazz-processes] Fix default value for color parameters
* [qjazz-processes] Fix file/folder input/outputs
* [qjazz-processes] Fix job's file path resolution; prevent root/workdir traversal
* [qjazz-processes] Callbacks ACL: require all resolved addresses to be allowed, deny unresolvable hosts
* [qjazz-processes] Require job realm for dismissing jobs, protect job realm against glob injection
* [qjazz-processes] Handle IPv6 addresses in callbacks ACL
* [qjazz-processes] Prevent glob injection with job identifier
* [qjazz-processes] Handle 'ServiceNotAvailable' exception
* [qjazz-core] Allow required fields with default value in schema models
* [qjazz-cache] Allow passing `CacheEntry` in `CacheManager.update`
* [qjazz-processes] Fix missing default value for job status `progress`
* [qjazz-processes] Fix models and schema generation
* [qjazz-core] Rewrite the toml config generator engine
* [qjazz-processes] Update OpenAPI specs
* [qjazz-processes] Fix ParameterFeatureSource schema definition
* [qjazz-processes] Allow filtering jobs by tag
* [qjazz-processes] Fix InputGeometry schema
* [qjazz-processes] Fix CORS handling
* [qjazz-core] Cache plugin metadata
* [qjazz-rpc] Enforce tcp/http2 connection keepalive 
* [qjazz-rpc] Ensure `O_CLOEXEC` is called when opening rendez-vous pipe
* [qjazz-processes] Simplify passing output formats from output schema
* [docker] Add qjazz-printserver to docker image

## 0.9.3

* [qjazz-rpc] Add project 'load' command in cli tool
* [qjazz-rpc] Make `get_config` returns the complete qgis configuration
* Improve logging project loading status

## 0.9.2

* [qjazz-rpc] Fix `num_workers` invalid value
* Use yapt-mngr' as plugin manager

## 0.9.1

* [qjazz-rpc] Fix buffer reset when sending QGIS response

## 0.9.0

* [qjazz-map] Allow bodyless POST 'pull project' request
* [qjazz-map] Apply middlewares to single-channel scope
* [qjazz-map] Do no panic if client TLS key is missing  
* [qjazz-map] Discard subtypes/charset for Form-POST guard
* [qjazz-map] Fix channels route ordering
* [qjazz-map] Protect against query param injection
* [qjazz-map] Fix channel config validation
* [qjazz-map] Fix public url when proxy headers are disabled
* [qjazz-rpc] Bound restore states
* [qjazz-rpc] Improve worker management
* [qjazz-rpc] Improve worker restoration
* [qjazz-rpc] Fix multiple race condition
* [qjazz-rpc] Fix incomplete config validation
* [qjazz-rpc] Fix server silent bind failure
* [qjazz-rpc] Fix client responses
* [qjazz-rpc] Fix Python/Rust round-trip messaging
* [qjazz-rpc] Improve catalog handling
* [qjazz-rpc] qjazz-map: Add landing page for admin api
* Fix qgis-plugin-manager dependencies

## 0.8.1

* Remove unreliable load balanced channel support

## 0.8.0 - 2026-05-21

* Use homogenous versionning across all modules
* Drop QGIS 3.34 support
* Fix processes input 'geometry'
* Fix api path in rpc Api message

## 0.7.0 - 2026-04-15

* Remove jobs webui
    - Use of deprecated framemorks
    - Trigger security alerts
* QGIS4 Support
* Add healthcheck in docker images
* Improve error handling
* Remove qjazz-admin managment module
    - Unnecessary code complexity
    - Cache managment API implemented in map proxy server
    - CLI managment tools.

## 0.6.0

* Enable custom project loader with cache handler
* Implement support for admin api 
* Fix QGIS deprecated api

## 0.5.0

## Added

* [processes] Add store API
* [rpc] Add list plugins command to qjazz-config utility
* [rpc] Restore qjazz-rpc-client as script


## 0.4.0

## Added

* [server] Support for tonic 0.14
* [processes] Implement generic worker/job 

## [Fixed]

* [processes] Constrain service id


## 0.3.0 - 2025-06-10

## Added

* [processes] Implement OGC processes callbacks requirements

### Fixed

* [processes] Fix Crs schema definition


## 0.2.0 - 2025-05-27

### Added 

* [core/config] Enable ConfBuilder registration as a service
* [core/cache] Implement streaming arbitrary resource from search paths
* [docker] Add 'install-plugins.sh' script
* [core/catalog] Set minimum QGIS version for project
* [core] QGIS server api aliases
* [core] Alternate QGIS request handler via extension module
* [rpc] Add cache 'dump' command for inspecting all workers.
* [docker] Define `QGIS_SERVER_CACHE_DIRECTORY` in entrypoint
* [server] Add option for disabling catalog listing
* [server] Allow passing location prefix in catalog 
* Implement dynamic paths for cache manager search paths
* Add OCI annotations in docker images

### Fixed

* [rpc] Fix configuration patching
* [rpc] Fix undefined checkout status on cache manager exception
* [rpc] Be consistent in get/set config command
* Prevent concurrent access to QGIS profile data in QGIS initialization
* Fix configuration issues
* Fix catalog update logic
* [rpc] Fix configuration update not applied on worker on first time

## 0.1.0 - 2025-04-11

### Added

* First release



