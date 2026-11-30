# Local R-universe Package Build and Check

This directory contains scripts for reproducing the R-universe package build and check process locally using Docker.

There are two stages:

1. **Source build:** Reproduce the R-universe source build, including dependency installation and vignette building.
2. **Package check:** Run `R CMD check` on the resulting source tarball.

The source build and package check can be run in the same container, or the built tarball can be transferred to a separate container for checking.

## Recommended approach

**The recommended approach is to run the package check in a new, independent container after the source build succeeds.**

This separates the source-build environment from the check environment and allows the check to be reproduced from an existing package tarball without repeating the source build.

The recommended workflow is:

```text
Local package checkout
        |
        v
Source-build container
        |
        |  build-package.sh
        v
Package tarball
        |
        |  get-built-tarball.sh (optional retrieval)
        v
Local package tarball
        |
        |  setup-check-container.sh
        v
Independent check-only container
        |
        |  run-check.sh
        v
R CMD check results
        |
        |  get-check-results.sh (optional retrieval)
        v
Local check diagnostics
```

The original same-container check workflow using `check-package.sh` remains available as an alternative.

## Requirements

- Docker
- A local package source checkout containing a `DESCRIPTION` file
- Network access from Docker containers to retrieve images and R-universe helper scripts

## Directory structure

```text
runiverse-local-check/
├── README.md
└── scripts/
    ├── start-container.sh
    ├── setup-environment.sh
    ├── build-package.sh
    ├── check-package.sh
    ├── get-built-tarball.sh
    ├── setup-check-container.sh
    ├── run-check.sh
    ├── reproduce-check.sh
    └── get-check-results.sh
```

## Part 1: Reproduce the R-universe source build

This workflow uses the R-universe `build-source` Docker image to reproduce the source build locally.

### 1. Start the source-build container

From the `runiverse-local-check` directory:

```bash
./scripts/start-container.sh /path/to/package
```

The package checkout is mounted inside the container at `/work`.

The default container name is `runiverse_biocheck`.

### 2. Set up the build environment

```bash
./scripts/setup-environment.sh
```

This prepares the R-universe build environment and downloads the helper scripts used by the build process.

### 3. Build the package

```bash
./scripts/build-package.sh
```

The script:

- Copies the package source into `/tmp/runiverse-check/source`.
- Installs required system dependencies.
- Installs package dependencies when the `DESCRIPTION` file changes.
- Checks for archived dependencies.
- Applies the R-universe vignette engine helper.
- Runs `R CMD build` using the R-universe build settings.

The resulting source tarball is written to:

```text
/tmp/runiverse-check/
```

The script lists the tarballs produced by the build.

### 4. Investigate build or vignette failures

If the source build fails, inspect the output from `build-package.sh` and investigate the reported errors.

The package source remains mounted at `/work`, so changes made in the local checkout are available to the container.

After making corrections, run the build again:

```bash
./scripts/build-package.sh
```

### 5. Retrieve the built tarball (optional)

To use the recommended independent check workflow, retrieve the tarball from the source-build container:

```bash
./scripts/get-built-tarball.sh ./package-build
```

This copies all `.tar.gz` files found in `/tmp/runiverse-check` into the specified local directory.

If multiple tarballs are present, select the one you want to check.

The script does not remove or modify the tarballs in the container.

## Part 2: Run the package check in an independent container (recommended)

This workflow starts a new container using the R-universe `base-image` and runs the package check against an existing source tarball.

It does not require the original source checkout or source-build container.

### 1. Create the check-only container

Pass the path to the package tarball:

```bash
./scripts/setup-check-container.sh ./package-build/package_1.0.0.tar.gz
```

The script:

- Pulls the R-universe `base-image`.
- Creates a new container named `runiverse_check_only`.
- Mounts the directory containing the tarball read-only at `/check-input`.
- Refuses to overwrite an existing container.

The tarball is accessed inside the container through `/check-input`.

### 2. Run the check

Pass the tarball filename (not its local path):

```bash
./scripts/run-check.sh package_1.0.0.tar.gz
```

The script prepares the check environment and:

1. Downloads the R-universe helper scripts.
2. Installs the package dependencies using `getdeps.R`.
3. Installs the package using `R CMD INSTALL --build`.
4. Runs `R CMD check` with the R-universe check environment.
5. Runs `results.R` to produce the check results.

The check output and diagnostics remain inside the container under:

```text
/tmp/runiverse-check/
```

The check process reports its result and exit status. A nonzero status can indicate that the package check itself found problems; it does not necessarily indicate a problem with the script.

### 3. Retrieve check diagnostics (optional)

To copy the check results to the local machine:

```bash
./scripts/get-check-results.sh ./package-check-results
```

The script retrieves the first `.Rcheck` directory it finds, along with available diagnostic files such as:

- `checkdetails.txt`
- `checkresults.txt`
- `install.log`
- `github_output.txt`
- `getdeps.R`
- `results.R`
- `check.Renviron`

Dependency libraries and generated binary package tarballs are not retrieved.

## Part 3: Alternative — check in the source-build container

The original workflow can also run the package check in the same container used for the source build.

After running `build-package.sh`, pass the tarball filename:

```bash
./scripts/check-package.sh package_1.0.0.tar.gz
```

The tarball must be present in `/tmp/runiverse-check` inside the `runiverse_biocheck` container.

This workflow uses the original check process and does not create a separate container.

**Note:** This is an alternative to the recommended independent check-only workflow. The two workflows use different installation commands: the original `check-package.sh` uses `R CMD INSTALL --library=mylib`, while the independent workflow uses `R CMD INSTALL --build`.

## Part 4: Convenience workflow

If a package tarball is already available locally, the complete independent check setup and execution can be started with one command:

```bash
./scripts/reproduce-check.sh /path/to/package_1.0.0.tar.gz
```

This runs:

1. `setup-check-container.sh`
2. `run-check.sh`

It creates a new check-only container and runs the check against the supplied tarball.

The container must not already exist. If it does, the setup script stops rather than overwriting it.

## Container management

The scripts do not automatically remove containers.

To inspect the containers:

```bash
docker ps -a
```

To stop a container:

```bash
docker stop runiverse_biocheck
```

or:

```bash
docker stop runiverse_check_only
```

To restart a stopped container:

```bash
docker start runiverse_biocheck
```

or:

```bash
docker start runiverse_check_only
```

To remove a container when it is no longer needed:

```bash
docker rm -f runiverse_biocheck
```

or:

```bash
docker rm -f runiverse_check_only
```

Removing a container also removes files stored only inside that container. Retrieve any tarballs or check diagnostics you want to keep before removing it.

## Configuration

The scripts support environment variables to override the default container names and images.

| Variable | Default | Purpose |
|---|---|---|
| `RUNIVERSE_CONTAINER` | Depends on script | Overrides the container name |
| `RUNIVERSE_IMAGE` | `ghcr.io/r-universe-org/build-source:latest` | Overrides the source-build image |
| `RUNIVERSE_CHECK_IMAGE` | `ghcr.io/r-universe-org/base-image:latest` | Overrides the independent check image |

For example, to use a different source-build container name:

```bash
RUNIVERSE_CONTAINER=my_build_container ./scripts/start-container.sh /path/to/package
```

For the independent check workflow:

```bash
RUNIVERSE_CONTAINER=my_check_container ./scripts/setup-check-container.sh /path/to/package.tar.gz
```

Use the same `RUNIVERSE_CONTAINER` value when running subsequent scripts against that container.

## Notes

- The source-build container and check-only container are independent.
- The check-only workflow operates on a source package tarball; it does not need the package source checkout.
- The optional tarball retrieval script copies all available source tarballs. If multiple builds have been performed, select the intended tarball before starting the independent check.
- The optional diagnostics retrieval script copies check output to the local machine. Otherwise, the diagnostics remain inside the container.
- The scripts intentionally do not automatically remove containers or retrieve files. This allows the build and check environments to be inspected and reused.