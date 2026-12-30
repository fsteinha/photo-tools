# Photo Tools Documentation

Start here for the architecture, feature scope, requirements, and operator
guidance.

## Architecture and feature guides

- [Photo Tools architecture](./photo-tools-architecture.md) describes the
  standalone CLI, shared photo-processing library, web application, storage
  boundaries, and script entry points.
- [Feature catalog and requirements trace](./photo-tools-features.md) indexes
  the user-visible capabilities and links each web feature to its requirements
  in the concept.
- [Web server architecture](./webserver-architecture.md) gives the detailed
  web runtime, authentication, authorization, persistence, workflows, and
  deployment-script view.

## Requirements and operations

- [Web server concept](../websrv/doc/project/webserver-concept.md) is the
  requirements source of truth (`FR-*` and `NFR-*`).
- [CR-0001](../websrv/doc/project/change-requests/CR-0001/CR-0001.md) tracks the
  administrator-facing Linux account-management change and its verification.
- [CR-0002](../websrv/doc/project/change-requests/CR-0002/CR-0002.md) records
  administrator profile creation, profile access assignment, and the
  regular-user no-profile experience.
- [CR-0003](../websrv/doc/project/change-requests/CR-0003/CR-0003.md) records
  showing the signed-in Linux username in the top bar.
- [Web server implementation plan](../websrv/doc/project/planning/webserver-implementation-plan.md)
  records task status and verification evidence.
- [Web server operator manual](./webserver-manual.md) covers installation,
  configuration, everyday use, maintenance, backup, restore, and troubleshooting.

