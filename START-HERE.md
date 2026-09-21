# Start here — Invariant OS

## What this download is

This is the source project for Invariant OS 0.1.0-alpha1, not an ISO and not a
Windows installer. Extract it first. Do not format a USB stick, partition Windows,
turn off BitLocker, or change your PC's boot settings for this step.

## 1. Create the GitHub repository

Create a repository named **invariant-os** in your GitHub account. Keep it private
while testing unless you deliberately want to make the source public. Skip the
options to add a README, `.gitignore` or license: this archive supplies them.

No repository was created or uploaded automatically by this starter download.
The GitHub connection available during creation returned no accessible repos.

## 2. Upload the contents, not the ZIP or its outer folder

On the empty repository page, select **uploading an existing file**. In an
existing repository, use **Add file → Upload files**.

Open the extracted `invariant-os` folder. Drag everything **inside** it
onto the upload area, including the `.github` folder and dotfiles. Commit the
files to the default branch, normally `main`.

At repository root you should see `README.md`, `Dockerfile`, `release.json`,
`app`, `live`, `scripts`, `tests` and `.github`. It should NOT all be inside an
extra `invariant-os` directory. Confirm `.github/workflows/build-live.yml`
is present. GitHub does not unpack a ZIP uploaded into a repository.

The project is small enough for a single browser upload. Do not add a token or
API key to the source or send one in chat.

## 3. Run the source checks first

Open **Actions → Check source**. The upload normally triggers this automatically;
the workflow also supports **Run workflow**. A successful source check is not a
boot test, but fix any failure here before attempting the image build.

## 4. Check Actions usage, then request a build

A Linux ISO can be several gigabytes. GitHub-hosted private-repository builds
and artifact storage are subject to your account's included allowances and
billing configuration. Check your GitHub Billing/Usage settings first. This
project does not enable billing or change your spending limits. A storage or
minutes limit can block a build/download; do not assume all image builds are free.

Open **Actions → Build Invariant OS ISO → Run workflow**, choose the default branch and
run it. This is a manual workflow: ordinary commits do not start full ISO builds.
No PAT or extra secret is required by the supplied workflow.

A successful run produces an artifact named `invariant-os-iso-<run number>-<run attempt>`.
Open the run, scroll to **Artifacts**, download it and extract it. Look for:

```text
invariant-os-0.1.0-alpha1-amd64.iso
SHA256SUMS
packages.tsv
build-info.json
LIVE-TESTING.md
```

Artifacts expire after 3 days in this configuration; download the result and
remove old artifacts to avoid accumulating storage. A separate small log
artifact is uploaded when a build reaches the logging stage, even if it fails.
Earlier setup errors are in the individual Actions step logs.

## 5. Test only in a virtual machine

Follow `docs/LIVE-TESTING.md`. Suggested initial allocation: 4 virtual CPU cores,
8 GiB RAM, ISO as the optical drive, and no physical-disk passthrough. No disk
installation is needed. Verify the desktop and Invariant Center before we change
its appearance further or prepare a hardware-specific image.

**Stop here for the first milestone. Dual-boot installation is a later step,
not something this prototype performs.**

## Troubleshooting the GitHub setup

No Actions workflows visible: check that `.github/workflows` is at the repository
root and on the default branch, not missing or nested inside the extracted folder.

No Run workflow button: confirm the workflow is on the default branch, Actions
are enabled, and you have write access.

Build failed: open the failed step and record the first actual error. A missing
package, low disk space, download failure, UI smoke-test error or quota problem
requires a specific fix; repeating the build is not evidence it will work.

## References

- Create a repo: https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-new-repository
- Browser upload: https://docs.github.com/en/repositories/working-with-files/managing-files/adding-a-file-to-a-repository
- Manual workflows: https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow
- Usage: https://docs.github.com/en/actions/concepts/billing-and-usage
