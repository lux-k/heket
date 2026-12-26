# Heket

![Heket logo](web_assets/heket_logo_small.png)

Heket is an open-source, local-first acoustic monitoring system for amphibian conservation, citizen science and education. It helps you discover what is calling, review the evidence and teach a local model to recognize the sounds of your own monitoring sites.

Originally developed to listen for frogs and toads at a backyard pond, Heket can now work with multiple live audio sources and recordings collected by field recorders. You can also preserve original field recordings and collect structured observations, such as water chemistry or habitat conditions, alongside your acoustic data.

**Local first. Learn locally. Share deliberately.**

Heket is part of [TurtlePond.us](https://turtlepond.us).

## Project status

Heket is actively developed and has primarily been tested by its developer. Independent field deployments and scientific evaluation are still developing. Expect rough edges, particularly with hardware and unfamiliar acoustic environments. Please [report issues](https://github.com/lux-k/heket/issues) if something does not work as expected.

Heket is intended for trusted operators on a private network. Do not expose its operational interface directly to the public internet. Classifications are predictions, not verified species observations or population estimates.

## What can Heket do?

- **Listen:** Acquire audio from network streams, attached microphones and compatible passive acoustic monitoring (PAM) recorders.
- **Detect:** Classify sounds, group related detections into calling bouts and surface acoustically interesting clips for review.
- **Review:** Listen to recordings, inspect spectrograms, verify predictions and apply labels to individual clips.
- **Learn:** Train and retrain a local classifier using community starter recordings and your own labeled examples.
- **Preserve:** Retain acoustic evidence and provenance, and optionally archive original recordings from field recorders to local or cloud storage.
- **Enrich:** Collect additional scientific observations using user-defined forms, associated with individual sources or the Heket installation as a whole.
- **Share:** Optionally contribute selected recordings to TurtlePond.us or publish observations through supported external integrations.

For advanced users, classifier and digital signal processing (DSP) overrides allow experimentation with alternative approaches without modifying Heket's core files.

![Example Heket interface](web_assets/screenshot.png)

## How local learning works

A model trained elsewhere may be unfamiliar with your microphone, local species and background sounds. Heket starts with a model you build, rather than shipping a universal pretrained classifier.

The simplest way to get started is to download relevant community clip packs from TurtlePond.us and train an initial model. As you review local recordings, correct mistakes and label unfamiliar sounds, those examples can become the basis for subsequent training. Local examples progressively replace community examples for their respective labels.

Include non-frog sounds in your training data. Rain, insects, traffic and other background noises are useful examples, not just interference. Use the `nonfrog_` prefix for non-frog labels, such as `nonfrog_wind`.

Internet access is needed for optional connected services, including downloading community packs, contributing recordings and external integrations. Core acquisition, classification, review and training can operate locally once the necessary software and training material are available.

## Before you start

Choose an audio source and a machine on which to run Heket.

| Source | Typical use |
| --- | --- |
| RTSP | An audio-enabled network camera or other compatible network stream |
| ALSA | A microphone or audio device connected to a Linux host |
| External Storage / PAM Device | Importing recordings from compatible field recorder media; tested with the Wildlife Acoustics Song Meter Micro 2 |

For a simple RTSP deployment, Docker Compose is a convenient option. For directly attached audio hardware or removable field media, a native Linux installation is the more straightforward starting point.

### Raspberry Pi

Heket has been tested on a Raspberry Pi 5 with 2 GB RAM. Active cooling is recommended for training, and an NVMe SSD is preferable to a microSD card for sustained recording writes. An RTC battery is useful when the device will operate without network time synchronization.

A basic build needs a Pi, suitable power supply, case and storage. An upgraded build adds an M.2 HAT, compatible SSD and cooling. Earlier example budgets were approximately US$113 for a basic build and US$143 for an upgraded build; these are illustrative, not current price quotes, and exclude the microphone or field recorder.

### Virtual machines

TensorFlow requires compatible CPU instructions. On single-host Proxmox/QEMU installations, the `host` CPU type is recommended. Other hypervisors may have equivalent settings.

## Installation

### Raspberry Pi / native installer

Start with 64-bit Raspberry Pi OS Lite, configure the hostname and time zone, and enable SSH if administering the machine remotely. The installer uses `/opt/heket` for the application, `/opt/heket-data` for persistent data, and `/opt/heket-env` for its Python environment. It installs dependencies, creates a service account if needed and enables the Heket systemd service.

```bash
curl -fsSL https://raw.githubusercontent.com/lux-k/heket/refs/heads/main/contrib/install.sh -o /tmp/heket-install.sh
# Inspect the script before executing it.
sudo bash /tmp/heket-install.sh
```

By default the installer selects the latest Git tag. You can supply an existing release tag as its argument to install a specific version. The installer is intended for a fresh installation; it refuses to overwrite an existing application directory.

### Docker Compose (recommended for RTSP)

Create a directory for your deployment and place the following in `docker-compose.yml`:

```yaml
services:
  heket:
    image: ghcr.io/lux-k/heket:latest
    container_name: heket
    restart: unless-stopped
    ports:
      - "5000:5000"
    volumes:
      - /etc/localtime:/etc/localtime:ro
      - ./heket-data:/data:rw
```

```bash
mkdir -p heket-data
docker compose up -d
```

The data volume should be retained when recreating the container. Restrict access to port 5000 to trusted users and networks. For a reproducible installation, select an appropriate published image tag rather than relying on `latest`.

### Build a container from source

From your deployment directory:

```bash
git clone https://github.com/lux-k/heket.git
mkdir -p heket-data
```

Use the preceding Compose example but replace the `image` property with:

```yaml
    build:
      context: ./heket
      dockerfile: docker/dockerfile
```

```bash
docker compose up -d --build
```

### Manual Python installation

On a Debian-based Linux host, install the native dependencies and create a virtual environment. Use Python 3.12 where available (the container uses this version). Additional hardware-specific dependencies and permissions may be needed for local microphones and removable media; the native installer is preferable for those workflows.

```bash
sudo apt install git python3 python3-venv ffmpeg libsndfile1 rclone
# Run the following in a writable directory.
git clone https://github.com/lux-k/heket.git
python3 -m venv heket-env
source heket-env/bin/activate
mkdir -p heket-data
ln -s "$(pwd)/heket-data" heket/data
cd heket
pip install -r requirements.txt
python heket_pipeline.py
```

For ALSA input, install `alsa-utils`. Removable-media acquisition requires host device access and the mount/format helper configured by the native installer.

## Quickstart

1. Open the Heket interface in a browser, using the host's address and port 5000 (for example, `http://192.168.100.10:5000`). A fresh installation opens Setup.
2. In **General**, review the configuration. Defaults are a reasonable starting point. Save any changes.
3. In **Audio Sources**, configure and enable at least one source. Enter a descriptive name and appropriate coordinates. For live audio, 16,000 Hz and a 15-second segment are reasonable starting values. For RTSP, obtain the audio stream URL from the equipment vendor.
4. In **TurtlePond.us**, use **Reconnect** under **Link to TurtlePond.us**. Follow the linking-code instructions, return to Heket and recheck the setup.
5. Choose **Download Clip Packs**. Select packs for the species you expect to encounter as well as suitable non-frog sounds. Use **Add clip packs** to begin building a model.
6. Wait for training to finish. Heket loads the new model and can classify incoming recordings.
7. Review detections, correct mistakes, label useful examples and retrain as you accumulate local recordings.

Additional sources and clip packs can be added later. Be conservative about changing model and audio parameters until you have established a working baseline.

## Working with detections

Use the detection review interface to listen to audio, inspect its spectrogram, evaluate a prediction and apply a label. Model confidence is not a substitute for human verification.

The **Interesting Detections** area helps prioritize uncertain clips for listening. Its default score uses fluctuations in audio amplitude (RMS); an interesting score is not evidence that a clip contains a frog or rare species.

When you hear a frog yourself, use the **Frog Calling** button to create an event around the current time. You can also create an event retrospectively. Event windows protect their associated recordings from normal deletion until the event is removed.

The per-class statistics help you see how many detections, labeled examples and contributions are associated with each class. Use those figures to inform review and corpus development, not as estimates of animal abundance.

## Preserving field recordings

When working with PAM recorders, consider keeping the original audio as well as the processed clips. Original recordings can be revisited when models improve or research questions change.

Heket supports optional original-recording archival to a configured storage destination. Supported storage options include local folders, AWS-compatible S3 and Azure Blob Storage through TurtlePond storage. Archival uses a local staging directory and a supervised rclone process.

Configure the destination in **Setup → Storage**, enable **Archive** in **General**, and select **Archive to Storage** for the relevant PAM Device under **Audio Sources**. Verify that original recordings arrive at the destination before relying on automated card reuse.

**Format After Processing** is optional and destructive: it clears the field recorder's card after processing. Leave it disabled until you have verified the import and archival workflow with expendable test media. Maintain a separate backup of important Heket data, including its database, configuration and models; audio archival alone does not back up the installation.

## Weather

Associate environmental conditions with acoustic detections from live-streaming sources using Weather Underground or a locally hosted [Halocline](https://github.com/lux-k/halocline) instance.

To enable weather integration, configure the **Weather Provider URL** in Heket's setup using the following URL template:

```text
http://server:port/wunderground/current?apiKey=XXXXXXX&format=json&numericPrecision=decimal&stationId=YYYYYY&units=m
```

Replace the following placeholders with values appropriate for your weather provider:

- `server:port` — Weather provider hostname and port, if applicable.
- `XXXXXXX` — API key.
- `YYYYYY` — Weather station identifier.

Ensure that the URL uses the appropriate protocol (`http` or `https`) and endpoint path for your weather provider. The `units=m` parameter requests weather measurements in metric units.

Moon phases and illumination will be estimated based on the observation date.

## Notifications

Heket can send notifications for events such as the onset of calling bouts. Pushover is the currently supported notification provider, though the modular notification architecture allows additional providers to be added with minimal effort.

To enable notifications, configure the **Notification Provider** in Heket's setup using the following template:

```text
pushover://token=TTTTTTT&user=GGGGGGGG
```

- `TTTTTTT` — API key.
- `GGGGGGGG` — Group or user ID to notify.

## Collecting additional observations

Acoustic recordings are only part of the picture. You may want to record water chemistry, water levels, habitat changes, equipment maintenance or manual survey observations alongside them.

Heket supports portable JSON record definitions. These describe the fields and validation rules for a form, where its records belong, and how individual observations are summarized. Import a definition through **Setup → Records**. Source-scoped records are managed from the relevant source information dialog; installation-wide records are managed in the Records tab.

You can create forms without programming by asking a general-purpose AI assistant to interpret an existing survey PDF or a written description of your requirements using Heket's published specification. Review and test the generated form before collecting data. No LLM is needed to use a form once it has been imported.

See [Working with custom records](RECORDS.md) for the workflow and the [Record Definition Specification](RECORD_DEFINITION_SPEC.md) for the technical contract.

## Backup and Recovery

Heket supports scheduled and on-demand recovery snapshots to protect the configuration, database, custom overrides, trained models, and labeled acoustic corpus associated with an installation.

Using rclone, Heket transfers labeled recordings and custom models to a configured storage destination, avoiding unnecessary duplication of previously uploaded assets. Timestamped recovery snapshots contain a consistent database backup, configuration files, and a manifest identifying the associated assets required for recovery. Snapshots can optionally be encrypted using AES-256.

A recovery utility (`contrib/snapshot_recover.py`) is provided to reconstruct the backed-up environment, retrieving the required assets from remote storage and restoring them to a separate directory without overwriting an existing installation.

Backup and recovery require a storage provider to be configured in Heket. This functionality is independent of original recording archival, allowing users to protect their accumulated labeling and classification work without duplicating their entire acoustic archive.

## Darwin Core Exports

Individual acoustic detections can be exported as Darwin Core Archives (DwC-A) directly from Heket's detection sharing interface.

Heket maps available detection metadata into Darwin Core terms and allows users to provide supplemental information, including contributor details, ORCID, identification verification status, licensing, location disclosure preferences, and occurrence remarks.

Frequently used export settings are retained between exports.

The resulting ZIP archive contains:

- Occurrence metadata
- Multimedia metadata
- Darwin Core archive descriptor (`meta.xml`)
- Ecological Metadata Language document (`eml.xml`)
- The associated WAV recording

Exports are generated locally and do not require connectivity to TurtlePond.us or other external services.

**Note:** The associated audio recording is embedded within the archive. GBIF's data validator expects multimedia resources to be referenced by externally accessible URLs. Public hosting of acoustic recordings and direct publication to GBIF are outside the scope of this feature.

## Data Access Layer (Datasette)

Heket includes an optional data access layer powered by Datasette, providing independent, read-only access to the local Heket database.

Datasette allows researchers to explore acoustic detections, environmental observations, custom records, and other locally maintained data without being limited to Heket's predefined reports and visualizations.

Capabilities include:

- Interactive database exploration and filtering
- Custom SQL queries
- Programmatic access through JSON and CSV endpoints
- Integration with external analytical tools such as R, Python, SAS, and Excel

The service can be enabled through Heket's configuration interface and is managed by Heket's process supervisor. When enabled, Datasette listens on port `8001` on the same host as Heket.

Like Heket's primary web interface, the data access layer is intended for trusted users within a private network. Operators should consider appropriate access controls before exposing the service externally.

**Note:** Initial database contention testing has been successful, but performance under large-scale analytical workloads has not been extensively evaluated. Please open a GitHub issue if you encounter contention or performance problems.

### Labeling Practice

Heket provides an interactive learning tool that allows users to
practice acoustic species identification using samples from the labeled
corpus. Users are presented with acoustic samples and multiple-choice
classification options, with immediate feedback on their selections.
Multiple presentation modes allow users to develop their identification
skills through audio and spectrogram interpretation.

Labeling practice is designed as a formative learning experience rather
than a scored assessment, helping users develop confidence in acoustic
identification before participating in observation verification.

### Site Publications

Heket can generate self-contained educational websites from verified
acoustic observations associated with a monitoring site. Publications
allow visitors to discover the species documented at a location, learn
about those species, listen to locally recorded calls, and view their
associated spectrograms.

Publications support site-specific customization of organizational
branding, photographs, descriptive content, and other assets, making
them suitable for conservation organizations, nature centers, educational
institutions, and individual monitoring projects.

Each publication is packaged as a portable archive containing static
HTML, CSS, JavaScript, images, and audio resources. Publications can be
hosted on any standard web server without requiring access to a running
Heket installation. Programmatic retrieval through the Heket API allows
external systems to automate publication updates.

## Sharing and privacy

Sharing is optional. Review recordings and observations before contributing them outside your installation. Treat exact locations of sensitive species, volunteer contact information and incidental human speech as potentially sensitive information. Apply your organization's access, retention and disclosure policies.

## Is Heket limited to frogs?

The acoustic classifier and training approach are not intrinsically restricted to amphibians. Other applications may be possible with appropriate labeled recordings and evaluation. Heket's current community recordings, user experience and development focus, however, are amphibian monitoring.

## License

Heket is licensed under the GNU Affero General Public License, version 3 only (AGPL-3.0-only).

Copyright © 2026 Kevin Lux.

Independently created record definitions, scientific observations, recordings and other user data are not subject to the Heket software license merely because Heket collects, stores or processes them. Third-party components retain their respective licenses.

See [LICENSE.txt](LICENSE.txt) for the complete license.
