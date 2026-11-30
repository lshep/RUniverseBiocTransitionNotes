# Local R-universe Package Build and Check

These scripts allow package developers to reproduce the R-universe Linux package build and check process locally using Docker.

The package source remains on the host machine and is mounted inside the Docker container at `/work`.

## Requirements

- Docker installed and running.
- A local checkout of the package to build and check.
- Internet access to download the Docker image and package dependencies.

The workflow uses:

`ghcr.io/r-universe-org/build-source:latest`

This is the R-universe build-source image, which includes the R-universe build tools.

## Directory layout

The scripts can be kept alongside a package checkout:

```text
DeveloperInstructions/
├── MyPackage/                 # Package source checkout
└── runiverse-local-check/
    ├── README.md
    └── scripts/
        ├── start-container.sh
        ├── setup-environment.sh
        ├── build-package.sh
        └── check-package.sh
```

The examples below assume the commands are run from the directory containing both the package checkout and `runiverse-local-check`.

## 1. Start the Docker container

Start the container, mounting the package checkout at `/work`:

```bash
./runiverse-local-check/scripts/start-container.sh ./MyPackage
```

The script:

- Pulls the latest `ghcr.io/r-universe-org/build-source:latest` image.
- Creates a persistent container named `runiverse_biocheck`.
- Mounts the package source at `/work`.
- Refuses to overwrite an existing container.

If the package checkout is the current working directory, use:

```bash
./runiverse-local-check/scripts/start-container.sh .
```

To use a different container name:

```bash
RUNIVERSE_CONTAINER=my_package_check \
    ./runiverse-local-check/scripts/start-container.sh ./MyPackage
```

To open an interactive shell inside the container:

```bash
docker exec -it runiverse_biocheck bash
```

## 2. Set up the build environment

Run this once for the package:

```bash
./runiverse-local-check/scripts/setup-environment.sh
```

This step:

- Creates a persistent R package library at `/work/pkglib`.
- Installs required system dependencies using `buildtools`.
- Installs R package dependencies.
- Checks for archived dependencies.
- Downloads the R-universe `actions/v12` check helper files:
  - `getdeps.R`
  - `check.Renviron`
  - `results.R`

Repeat this step when package dependencies or system requirements change.

## 3. Build the package

After editing the package source on the host, build it:

```bash
./runiverse-local-check/scripts/build-package.sh
```

The script runs `R CMD build` using the R-universe vignette compatibility helper.

The resulting source tarball is written to:

```text
/tmp/runiverse-check/
```

inside the Docker container.

The tarball filename is determined by the package name and version in `DESCRIPTION`.

## 4. Check the package

Pass the tarball filename produced by the build step:

```bash
./runiverse-local-check/scripts/check-package.sh MyPackage_1.0.0.tar.gz
```

The check script:

1. Prepares check-stage dependencies using R-universe's `getdeps.R`.
2. Installs the package tarball into a separate `mylib` library.
3. Runs `R CMD check` with the R-universe `check.Renviron` settings.
4. Uses `--no-manual --no-vignettes`, matching the Linux check action.
5. Runs R-universe's `results.R` to interpret the check results.

## 5. Rebuild and recheck after source changes

The package source is edited on the host. Changes are immediately visible inside the container through the `/work` mount.

After making changes:

```bash
./runiverse-local-check/scripts/build-package.sh
```

Then run the check again with the new tarball filename:

```bash
./runiverse-local-check/scripts/check-package.sh MyPackage_1.0.1.tar.gz
```

You do not need to repeat the complete environment setup for ordinary source changes.

The check script reinstalls the package from the newly built tarball each time. Dependencies remain available in `/work/pkglib`.

## 6. Container management

The container is persistent and can be stopped when not in use:

```bash
docker stop runiverse_biocheck
```

Restart it later:

```bash
docker start runiverse_biocheck
```

The package checkout remains on the host, and the dependency library remains inside the container.

To remove the container when finished:

```bash
docker rm -f runiverse_biocheck
```

This does not remove the host package checkout or the Docker image.

## Notes and limitations

- This workflow reproduces the R-universe build and Linux check stages as closely as practical for local development.
- The build and check operations use the R-universe `actions/v12` helper scripts.
- The Docker image and installed dependencies are persistent.
- A persistent environment may differ from a fresh CI runner because previously installed packages and system dependencies remain available.
- For investigating a failure that may depend on a clean environment, create a new container rather than reusing one with an existing package library.
- Results may differ from CI because of repository state, R version, operating system, and preinstalled system or TeX packages.