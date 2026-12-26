# Heket Release Notes

## v0.28

This release expands Heket's operational readiness with backup and recovery capabilities, Darwin Core exports, and a data access layer powered by Datasette.

### Backup and Recovery
- Heket can be configured to back up its database, configuration, custom override code, and labeled acoustic corpus.
- Optional AES-256 encryption can be applied to recovery archives.
- The backed-up corpus is treated as immutable, with new files added but existing files retained.
- A recovery script is provided to reconstruct an installation from a recovery snapshot without overwriting an existing installation.
- Backup and recovery require a storage provider to be configured in Heket.

### Darwin Core Exports
- Individual detections can be exported as Darwin Core archives.
- Existing detection metadata is automatically mapped to the appropriate Darwin Core terms.
- The associated WAV file is embedded in the ZIP archive. Note that GBIF's data validator expects multimedia resources to be referenced by externally accessible URLs. Public hosting of recordings is outside the scope of this feature.
- Supplemental metadata not maintained by Heket, such as contributor information, ORCID, licensing, and location disclosure preferences, is remembered between exports.

### Data Access Layer
- Heket includes an optional Datasette service that provides independent, read-only access to Heket's database.
- Datasette supports interactive SQL queries and programmatic data access through JSON and CSV endpoints, enabling integration with external analytical tools.
- The service is managed by Heket's process supervisor.
- Initial database contention testing has been successful, although extensive testing under large-scale analytical workloads has not yet been performed. Please open a GitHub issue if you encounter problems.
- The service binds to port 8001 on the same IP address as Heket.

### Species Enrichment
- Introduces species enrichment using Wikipedia as the initial information provider.
- Retrieves a representative species image, short descriptive extract, and licensing and attribution details with zero user configuration.
- Available for any classification label with an associated scientific name, regardless of taxonomic group.
- Caches successful and unsuccessful lookups locally to minimize external requests.
- Designed to accommodate additional information providers in the future.
- Retrieves IUCN Red List status via Wikidata.

### Change Observation Time for Forms
- Allows users to specify or modify the date and time of an observation.
- Defaults to the user's current local date and time when creating a new observation.
- Supports retrospective entry of field observations and historical data.

### Approximate Lunar Phases
- Displays the approximate moon phase and illumination below the weather.

### Labeling Practice
- Introduces an interactive learning experience for practicing acoustic species identification using Heket's labeled corpus.
- Presents acoustic samples alongside multiple-choice classification options with immediate feedback.
- Supports different presentation modes, including audio and spectrograms.
- Designed as a formative learning tool rather than a scored assessment.

### Monitoring Sites
- Introduces monitoring sites as a logical grouping of acoustic acquisition sources associated with a monitoring location.
- Multiple sources can be associated with a single site.
- Site association is optional and does not affect existing acoustic acquisition or classification workflows.
- Sources can be reassigned between sites without modifying their underlying observations.
- Provides the foundation for site-specific data access and publication.

### Site Publications
- Introduces the ability to generate self-contained educational websites from verified acoustic observations associated with a monitoring site.
- Publications include a customizable landing page, a catalog of documented species, and individual species information pages.
- Species pages incorporate descriptive information, photographs, locally recorded calls, spectrograms, and recording provenance.
- Automatically incorporates available species enrichment information, including photographic licensing and attribution.
- Supports site-specific customization of organizational branding, photographs, descriptive content, and publication assets.
- Uses responsive layouts suitable for desktop and mobile devices.
- Publications are generated as portable archives containing static HTML, CSS, JavaScript, images, and audio resources.
- Generated publications can be hosted independently on standard web servers without requiring access to a running Heket installation.
- Supports programmatic publication retrieval through the Heket API, enabling external systems to automate publication updates.

## v0.27

This release expands Heket's support for field recorder workflows, original audio preservation, local acoustic analysis and user-defined observations.

### Custom records

- Import portable JSON record definitions and create forms for environmental measurements, field observations or other supporting information.
- Associate records with an individual audio source or the entire Heket installation.
- Create, edit and delete saved records; generate readable observation summaries from their definitions using JMESPath.
- Manage record definitions in Setup, including enabling and disabling individual versions.
- Generate or refine definitions using an external LLM and the published [Record Definition Specification](RECORD_DEFINITION_SPEC.md). AI is not required at form runtime.

### Field acquisition and archival

- Add removable-media acquisition status reporting and an SD card reader status widget.
- Add optional formatting of recorder media after processing.
- Add configurable archival of original PAM audio, with per-source selection and a local staging directory.
- Add local folder, AWS-compatible S3 and Azure storage options through TurtlePond storage.
- Add rclone as a dependency and supervise the archival process from the pipeline.
- Correct numeric handling of source latitude and longitude.

### Acoustic analysis and extensibility

- Add a classifier-only demonstration mode.
- Add an experimental RMS-based interestingness metric to help prioritize uncertain recordings for review.
- Introduce a DSP class and support local overrides of classifier and DSP components.
- Correct low-confidence predictions appearing in calling bouts.
- Display per-class detection, labeling and contribution counts.

### Interface and dependencies

- Reorganize Setup into tabs and add source information and record dialogs.
- Add JMESPath and Jedison for observation summaries and form rendering.
- Adopt AGPL-3.0-only licensing for Heket.

### Deployment notes

Native installations need rclone for archival; removable-media formatting also depends on the host-side utilities and permissions established by the installer. Review the updated installation instructions before deploying.

Back up the existing Heket data directory before upgrading. Test audio acquisition and archival before enabling automatic SD card formatting. Imported originals and the Heket database have different backup requirements.

The interestingness metric is experimental and does not establish species identity or rarity. Review generated forms and classifier results before relying on them for scientific observations.
