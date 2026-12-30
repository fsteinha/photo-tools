# Photo Tools Web Server

The operator manual covers prerequisites, installation, first-time setup,
everyday use, account administration, backups, upgrades, and troubleshooting.

**[Open the Photo Tools Web Server Operator Manual](../docs/webserver-manual.md)**

Architecture references:

- [Photo Tools system architecture](../docs/photo-tools-architecture.md)
- [Feature catalog and concept requirements](../docs/photo-tools-features.md)
- [Detailed web-server architecture](../docs/webserver-architecture.md)
- [Web-server requirements concept](doc/project/webserver-concept.md)

For deployment, use [`tools/init.sh`](../tools/init.sh) once to configure the
Compose project and data roots, then [`tools/start.sh`](../tools/start.sh) for
subsequent build-and-start operations. The initializer delegates provisioning,
administrator bootstrap, and health checks to `websrv/docker-setup.sh`.
Deployment settings are saved separately from the Compose YAML at
`${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json`.
