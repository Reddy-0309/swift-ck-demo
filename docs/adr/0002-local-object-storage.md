# 0002: SeaweedFS for local object storage

**Status:** proposed, waits for approval at the phase 1 review. It changes default D-05.

**Decision.** Compose and CI use SeaweedFS as the S3-compatible server in place of a MinIO image.

**Why.** MinIO stopped publishing community images, and the maintained rebuilds are on registries that could not be
reached or checked when this was built. SeaweedFS publishes its own images on Docker Hub and is Apache-2.0. The parts we use
work: presigned multipart upload, checksums, range reads and CORS.

**Consequences.**
- Only local development and CI are affected. Production uses managed S3 or R2.
- The application knows only the `SCK_S3_*` settings, so going back means changing one Compose service.
- Object Lock on the audit bucket is a production setting and has to be tested there.
