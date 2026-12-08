# ── The pins every stage shares ────────────────────────────────────────────
#
# BASE IS WRITTEN ONCE AND USED BY FOUR STAGES. YAZ is compiled in the first and loaded in
# the last, so they have to be the same image: a library built against one musl and linked
# into another is the failure this whole arrangement exists to prevent. The venv and app
# stages build on it for the same reason one level up: the virtualenv's interpreter link,
# its compiled extensions and every bytecode file are made for this Python and no other.
# Writing the image out twice with a pipeline check comparing the copies would store one
# fact twice with a guard bolted on. Verified under kaniko v1.28.3 that this shape works
# and that `--build-arg YAZ_BUILDER=...` still overrides only the builder half.
#
# Renovate bumps this line: the dockerfile manager reads an `ARG` default that a `FROM`
# consumes, and the venv, app and runtime stages consume it directly.
ARG BASE=python:3.14.10-alpine@sha256:5862d971d1f0ae26b258cefa4e893556b1d3aba81bd2ff30888704ad378bab67

# Bumped by hand, and BOTH LINES TOGETHER. A version moved without its hash fails the
# build at `sha256sum -c`, which is the failure you want. Renovate raises the version half
# from the upstream git tags and cannot know the hash, so its merge request is expected to
# be red until somebody pastes the new one in; that is why it is not automerged.
#
# **The hash is trust on first use.** IndexData publish no signature and no checksum file
# alongside the release, so nothing corroborates it. See docker/build-yaz.sh.
ARG YAZ_VERSION=5.38.1
ARG YAZ_SHA256=755835efe8385d88725cc46a3b34dae2f5e784950832cbbe7f09ca0398de344c

# ── Stage 1: YAZ, the Z39.50 client library ────────────────────────────────
#
# Alpine packages no YAZ, so it is compiled here. Why it is here at all, and why not
# Debian: docs/architecture.md, "The Z39.50 client library".
#
# THIS STAGE IS FIRST SO IT CAN BE BUILT ALONE. `--target yaz` builds every stage up to
# the target and skips the rest, so with this at the top the pipeline can produce a
# prebuilt image without also running the Bun install.
#
# YAZ_BUILDER IS THE WHOLE MECHANISM, and it takes this shape because of what kaniko
# does and does not substitute. Measured against kaniko v1.28.3 on 2026-08-28:
#
#   COPY --from=${SOME_ARG}   fails outright, "could not parse reference: ${SOME_ARG}"
#   FROM ${SOME_ARG}          works, and --build-arg overrides the default
#
# So the parameter is the BASE OF THIS STAGE rather than the source of a COPY, which is
# the reverse of the obvious shape. Handed the plain base image, this stage compiles YAZ
# in about a minute. Handed a prebuilt image, build-yaz.sh finds its own build id already
# in /opt/yaz and returns in milliseconds.
#
# **Correctness does not depend on which, and it does not depend on the pipeline either.**
# The build id names the YAZ version, the tarball hash and the recipe, so a prebuilt image
# that disagrees on any of them is recompiled here, and a library that does not load
# against this image's musl and packages is refused by the load check in the runtime
# stage. The pipeline's tag is a performance optimisation on top of that, not the guarantee.
ARG YAZ_BUILDER=${BASE}
FROM ${YAZ_BUILDER} AS yaz

ARG YAZ_VERSION
ARG YAZ_SHA256
ENV YAZ_VERSION=$YAZ_VERSION YAZ_SHA256=$YAZ_SHA256

COPY docker/build-yaz.sh /tmp/build-yaz.sh
RUN sh /tmp/build-yaz.sh build && rm -f /tmp/build-yaz.sh

# ── Stage 2: Build the React PWA with Bun ──────────────────────────────────
FROM oven/bun:1.4.5-alpine@sha256:da816670775f4c2b4e990b6b1847cf5540dcdc721a42033dd331ce7a88ba6a3b AS frontend
WORKDIR /app/frontend

COPY frontend/ .
# The version the About card shows. The frontend is built here, in a stage with no
# .git and no CI variables, so the tag cannot be discovered and has to be handed in.
# Empty on a local build, which is correct: vite.config falls back to git describe,
# and to `unknown` when there is no git either.
ARG APP_VERSION=""
ENV CI_COMMIT_TAG=$APP_VERSION

# **ONE RUN, SO NO LAYER EVER HOLDS node_modules.** Only `dist` leaves this stage,
# but the pipeline's kaniko caches every RUN layer in a registry. A separate
# `bun install` layer would be the whole of node_modules, which a cold build pushes and
# a warm one spends longer unpacking than the install itself takes. Installing again on
# every build costs seconds. Splitting the install back out above `COPY frontend/ .` is
# the usual Docker idiom and brings that layer back.
#
# --frozen-lockfile fails the build if the lockfile and manifest disagree, rather
# than silently resolving something the lockfile never pinned. bunfig.toml arrives
# with the sources and configures the security scanner that screens packages during
# this install. `build` type checks what ships first, by `tsconfig.build.json`, so a
# type error fails the image build. The install cache is pointed at a path this line
# deletes: left at its default, under root's home, it would put about as much again as
# node_modules into the layer.
#
# `chmod -R a+rX,go-w dist` for the reasons the app stage gives: Vite copies `public/`
# with the modes the checkout gave it, so the app's user may be unable to read a file, or
# able to write one.
#
# `collect-notices.ts` writes the JavaScript half of the third party notices, from the
# record the build just left and the licence files in node_modules, so it runs before
# node_modules goes. A shipped package with no licence text fails the build here. The
# notices stage below formats it; its output lands outside dist, which ships whole.
RUN BUN_INSTALL_CACHE_DIR=/tmp/bun-install-cache bun install --frozen-lockfile \
    && bun run build \
    && bun run scripts/collect-notices.ts /app/notices/javascript.json \
    && chmod -R a+rX,go-w dist \
    && rm -rf node_modules /tmp/bun-install-cache

# ── Stage 3: The Python virtualenv, built where uv is ──────────────────────
#
# uv builds the virtualenv and nothing in the running image invokes it, so the binary
# stays in this stage and only /app/.venv crosses to the runtime. Shipped, it would be
# a layer of its own on every pull and one more binary for a scanner to find an
# advisory in. The base is the runtime's own, because the venv's interpreter link and
# every compiled extension in it point at that base's Python, at the same path.
#
# HIGHER RISK HERE THAN IN WEBPAGE, AND VERIFIED RATHER THAN ASSUMED. musl breaks
# manylinux wheels, and unlike webpage this backend leans on compiled packages:
# bcrypt, pydantic-core, uvloop, httptools, watchfiles, sqlalchemy, pyyaml.
# Before the switch, the whole lockfile was resolved inside python:3.14.7-alpine: all
# 28 runtime packages installed from musllinux wheels in about two seconds, nothing
# fell back to a source build, and the dev group resolved too. Installing is not
# running, so the C extensions were then exercised: bcrypt hashed a password, verified
# it, and correctly rejected a wrong one; uvloop actually supplied the event loop;
# SQLAlchemy opened SQLite and ran a query; pydantic-core validated a model.
#
# Keep that bar for new dependencies. A package with a C extension and no musllinux
# wheel will not fail politely: uv will try to build it from source and die for want
# of a compiler, in CI, at image-build time.
FROM ${BASE} AS venv
WORKDIR /app

# NOTE THE SOURCE PATH. The Debian uv image ships the binary at /uv; the -alpine
# variant ships it at /usr/local/bin/uv. Copying /uv from the alpine image fails with
# "failed to get fileinfo for /kaniko/deps/.../uv: no such file or directory", which
# reads like a kaniko cross-stage bug and is really just a missing file.
COPY --from=ghcr.io/astral-sh/uv:0.13.13-alpine@sha256:d5f4719a244ddd549bc32a652ccbece5bb7773507e2d140a1f77092609326dbb /usr/local/bin/uv /bin/uv

ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

COPY backend/pyproject.toml backend/uv.lock ./
# --no-dev omits pytest, ruff and mypy: the test tooling has no place in a
# runtime image. --frozen refuses to silently re-resolve the lockfile.
#
# **The bytecode is compiled here as unchecked hash, not by uv.** uv's own option
# writes timestamp bytecode, which is valid only while each source keeps the mtime it
# had when compiled, and nothing promises that across the COPY into the runtime stage.
# There the venv is owned by root, so a stale file could not be rewritten and every
# start would compile the dependencies again in memory. Unchecked hash bytecode is
# never compared with its source, which is right for an image nobody edits in place.
#
# **`go-w` because uv creates `.venv/.lock` writable by everybody**, under the build's
# umask of 022 too, and the COPY into the runtime keeps that mode. Without it the process
# can write one file under /app outside DATA_DIR.
RUN uv sync --frozen --no-cache --no-dev --no-install-project \
    && python -m compileall -q -j 0 --invalidation-mode unchecked-hash .venv \
    && chmod -R go-w .venv

# ── Stage 4: The application's sources, compiled and readable ──────────────
#
# **The runtime's /app is root's, so the modes decide what the app can do with it.** A
# COPY from the build context keeps the modes the checkout gave each file. A checkout
# made under umask 077 leaves files at 0600 and directories at 0700: root reads them,
# uid 1000 cannot import a module or open a template. One made under umask 000 leaves
# every file writable by everybody. The pipeline's checkout is neither, so its green
# build shows neither failure. `a+rX` makes every file readable and every directory
# traversable; `go-w` takes write from everybody but root. It runs here, in a stage of
# its own, because a chmod in the runtime stage would copy every file it touches into
# one more layer.
#
# **Precompiled because the process cannot write under /app.** Python writes a
# `__pycache__` beside each module it imports, silently skips it when the directory
# is not writable, and then compiles every module in memory again on every start.
# Unchecked hash for the reason given in the venv stage. The chmod comes after the
# compile so it also covers the `__pycache__` directories and files the compile creates.
FROM ${BASE} AS app
WORKDIR /app
COPY backend/ .
RUN python -m compileall -q -j 0 --invalidation-mode unchecked-hash . \
    && chmod -R a+rX,go-w .

# ── Stage 5: The third party notices ──────────────────────────────────────
#
# One file naming every third party package the image ships and carrying its licence
# text: the JavaScript the browser is served, every distribution in the virtualenv, YAZ,
# the font embedded in printed labels and the common password list a patron's password
# is checked against. MIT, BSD, Apache and the font's licence each ask for the notice to
# travel with copies, and an image published on Docker Hub is a copy. `docker/notices.py`
# says what it reads and what fails it; it is standard library only, so it runs offline
# on the base. The script and the copied venv stay in this stage, and only the one file
# crosses, into `static` beside the OCR engine's notice, where the Appearance page links
# both.
FROM ${BASE} AS notices
ARG YAZ_VERSION
WORKDIR /notices
COPY docker/notices.py docker/ocr-engine-notices.txt ./
COPY backend/fonts/LICENSE.txt ./dejavu-LICENSE.txt
COPY backend/common_passwords/LICENSE.txt ./seclists-LICENSE.txt
COPY --from=frontend /app/notices/javascript.json ./javascript.json
COPY --from=venv /app/.venv/lib ./venv-lib
COPY --from=yaz /opt/yaz-notice/LICENSE ./yaz-LICENSE
RUN python -I notices.py --javascript javascript.json \
        --site-packages venv-lib/python3.*/site-packages \
        --yaz yaz-LICENSE --yaz-version "${YAZ_VERSION}" \
        --extra ocr-engine-notices.txt --extra dejavu-LICENSE.txt --extra seclists-LICENSE.txt \
        --out third-party.txt \
    && chmod a+r,go-w third-party.txt

# ── Stage 6: The FastAPI server ────────────────────────────────────────────
#
# Alpine, matching stage 1. Moved off python:3.14.7-slim (Debian 13) on 2026-08-18,
# alongside the same move in the webpage project, where the first gating image scan
# blocked on CVE-2026-53615 in util-linux: nine binary packages from one source, none
# of which a uvicorn process ever invokes, and with no fixed base image to bump to.
# Debian's userland is apt, dpkg and their dependencies: findings waiting to happen
# against software that is never executed. Alpine's is busybox and musl.
FROM ${BASE}

# ── The YAZ tree ───────────────────────────────────────────────────────────
#
# Two checks, and they answer different questions. This one asks whether the tree is the
# build this Dockerfile describes: the version, the tarball it came from, and the recipe
# that made it. Whether it actually LINKS in this image is a separate question, checked
# further down once its libraries are installed, by running it.
#
# **BE CLEAR ABOUT WHAT THIS ONE CAN AND CANNOT CATCH.** In an ordinary build it cannot
# fire: the yaz stage runs from the same pins and the same recipe file, so the stamp
# matches by construction. It is a check on the COPY source, and the thing it would catch
# is somebody pointing `--from` at a tree this Dockerfile did not describe. **It does not
# catch a different subset of the SAME build**, because the recipe writes the same id into
# /opt/yaz and /opt/yaz-runtime alike, so copying the full tree would pass here and
# silently ship the headers, the documentation and the two libraries the runtime subset
# exists to leave out. The guarantee that the library works in this image is the load
# check below, not this line.
ARG YAZ_VERSION
ARG YAZ_SHA256
COPY --from=yaz /opt/yaz-runtime /opt/yaz
COPY docker/build-yaz.sh /tmp/build-yaz.sh
RUN sh /tmp/build-yaz.sh verify && rm -f /tmp/build-yaz.sh

# Alpine ships no package manager userland worth keeping current beyond this, but the
# principle that bit webpage applies here too: pinning a base image by digest pins its
# PATCH LEVEL, and the digest stops moving while the distro keeps publishing fixes.
#
# **This line is only true if the layer is not cached**, and on 2026-08-27 it was not
# true: kaniko's default cache TTL is two weeks, so this ran once and every release
# afterwards inherited that day's patch level. v0.10.0 was refused by `verify:image`
# over a fixed openssl HIGH the upgrade should have taken. `release:build` now passes
# `--cache-ttl=6h`; if that flag is ever removed, this line becomes decorative again.
RUN apk upgrade --no-cache

# ── YAZ's runtime dependencies ─────────────────────────────────────────────
#
# libyaz links libxml2, libxslt and gnutls, and the base image carries none of them.
# THE COST IS 2.7 TIMES WHAT THE FIRST ESTIMATE SAID, because the estimate costed three
# packages and apk installs TEN. Measured 2026-08-28 on this exact base by `du -sk /`
# before and after, Alpine 3.24.1, package count 30 to 32 to 40:
#
#   libxml2 + libxslt                                        +1,384 KiB
#   gnutls, which drags in nettle, gmp, p11-kit, libtasn1,
#   libunistring, brotli-libs and libidn2                    +7,704 KiB
#                                                            ───────────
#   packages, against the 3,359 KiB first estimated           9,088 KiB   2.7x
#   /opt/yaz below                                           +1,844 KiB
#                                                            ───────────
#   in the image                                             10,932 KiB
#
# The 2.7 is packages against packages. An earlier version of this said 3.3x, which put
# /opt/yaz in the numerator and not the denominator.
#
# **gnutls and its seven dependants are 85% of the package cost, 70% of the total above,
# and buy Z39.50 over TLS**, which no target measured for #92 uses: every one answers
# plaintext on 210, 2100 or 9991. Dropping it is a capability decision, not a build
# tidy-up, so it is recorded rather than taken.
#
# **AND IT IS TWO EDITS, NOT ONE.** `./configure --without-gnutls` in docker/build-yaz.sh
# stops libyaz linking it; the 7,704 KiB leaves the image only when `gnutls` also comes
# off the line below. The build id makes the recompile automatic. It does not touch this
# line, and an earlier version of this comment claimed there was "nothing else to
# remember", which was wrong about the larger half.
#
# **What gnutls buys is transport encryption AND peer authentication, the second only
# because it is asked for.** YAZ verifies an `ssl:` target's certificate from 5.38.0, behind
# the ZOOM option `check_cert`, default 0, which `_options()` in backend/z3950_yaz.py sets
# on every connection. It verifies against the system trust, `ca-certificates`, named on
# the line below although the base image carries it today: a base without it fails every
# `ssl:` target closed, and that looks like each of them being down. gnutls reads it as the
# unprivileged user. The reasoning is in docs/decisions.md, "YAZ checks a TLS target's
# certificate".
RUN apk add --no-cache libxml2 libxslt gnutls ca-certificates

# ── And now make it actually link ──────────────────────────────────────────
#
# **THIS REPLACES A STRING COMPARISON WITH THE THING THE STRING WAS A PROXY FOR.** The
# build id used to carry the musl version so this stage could refuse a library built
# against a different libc. That was wrong twice over: it was read before `apk add
# build-base`, which upgrades musl whenever the repository is ahead of the pinned digest
# (`musl-dev` depends on `musl=<exact version>`), and it said nothing at all about
# libxml2, libxslt or gnutls, which libyaz also links.
#
# Loading the library answers all of it at once, and answers the question that actually
# matters rather than a proxy for it: musl, all three shared libraries, and the install
# prefix, since libtool baked /opt/yaz/lib into the binary as its RUNPATH and a tree
# copied anywhere else cannot find itself. A missing library names itself and exits
# non-zero.
#
# The image smoke test runs the same command again on the finished image. That is not
# duplication: this line fails the BUILD, in any build including somebody's own
# `docker build`, while the smoke test proves it in the artefact that is about to be
# published, after the unprivileged user and the file ownership are in place.
# `LD_BIND_NOW=1` resolves every symbol at load instead of on first call, so a missing
# one fails here rather than at some later request. Measured to work: the same binary
# loads clean with it set.
RUN LD_BIND_NOW=1 /opt/yaz/bin/yaz-client -V | grep -q "^YAZ version: ${YAZ_VERSION} " \
    || { echo "the YAZ in /opt/yaz does not load, or is not ${YAZ_VERSION}" >&2; \
         /opt/yaz/bin/yaz-client -V >&2 || true; exit 1; }

WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH"

# ── Everything under /app is root's, except DATA_DIR ───────────────────────
#
# Every COPY here leaves its files owned by root, and nothing chowns them afterwards.
# A `chown -R` of /app below these lines would be a second full copy of every file it
# touches, because a chown in a later layer rewrites them all: the venv and the
# sources twice over in every image, under a new digest on every build because the
# sources change on every build. It would also let the process rewrite its own code
# and dependencies, which it never needs to do. A chmod here costs the same, which is
# why the app and frontend stages open the modes before their files cross.
COPY --from=venv /app/.venv /app/.venv
COPY --from=app /app /app

# Only the compiled assets cross from the frontend stage: no Bun, no node_modules,
# no TypeScript sources in the shipped image.
COPY --from=frontend /app/frontend/dist ./static
COPY --from=notices /notices/third-party.txt ./static/licences/third-party.txt

# The licence travels with the copy, because MIT conditions the grant on the
# notice being included in every copy of the software and an image is a copy.
# Apache-2.0 clause 4(a) asked for the same and this line was missing under it.
# `frontend/tests/licence.test.ts` fails if it goes, and reads only this stage, so the
# file is copied here rather than through the app stage. The process never opens it,
# so its read bits do not matter; the user RUN below takes its write bits from
# everybody but root, which costs one layer holding this one file.
COPY LICENSE ./LICENSE

# DATA_DIR holds the SQLite database and uploaded covers, and is the path to
# mount a volume at. Created below, owned by the app's user, so a first run works
# with no volume, and so an empty named volume mounted here starts with that owner.
ENV DATA_DIR=/app/data

# ── Run as a non-root user ─────────────────────────────────────────────────
#
# uid/gid 1000 specifically, not an arbitrary or system-allocated id: the
# Kubernetes chart chowns its NFS volume to 1000:1000 from an initContainer,
# because fsGroup does not work on that storage class (an NFS volume has no
# fsType, so the kubelet skips ownership management entirely). Mismatch here
# means the app cannot write its own database.
#
# adduser fails the build if 1000 is already taken, which is the behaviour we
# want. A silently different uid would surface much later as a permissions
# error on a mounted volume.
#
# busybox adduser/addgroup, not shadow's useradd/groupadd: Alpine does not install
# shadow, and the build would fail with "command not found". -D creates the account
# with no password and -H skips the home directory, which a service account wants.
#
# The chown names DATA_DIR and nothing else. Widening it to /app copies the whole
# application into one more layer; the section above says what that cost.
RUN addgroup -g 1000 app \
    && adduser -D -H -h /app -u 1000 -G app app \
    && mkdir -p "$DATA_DIR/covers" \
    && chown -R 1000:1000 "$DATA_DIR" \
    && chmod go-w LICENSE

# ── Drop pip and setuptools ────────────────────────────────────────────────
#
# Nothing here uses them. Dependencies arrive as the uv-built virtualenv above, which
# uv creates WITHOUT pip, and PATH puts that venv first. These are the base image's
# copies sitting unused in /usr/local.
#
# Unused is not harmless: a scanner cannot tell a package you ship from one you run.
# The same deletion in the webpage project removed two of its three blocking findings
# outright (CVE-2025-47273 in setuptools, and GHSA-6v7p-g79w-8964 in msgpack, which is
# reachable only because pip VENDORS msgpack). It removes the category as well as the
# instances: pip vendors a dozen libraries, each a future finding against code nothing
# calls.
#
# Before USER, since /usr/local is root-owned.
RUN rm -rf /usr/local/lib/python3.14/site-packages/pip \
           /usr/local/lib/python3.14/site-packages/pip-*.dist-info \
           /usr/local/lib/python3.14/site-packages/setuptools \
           /usr/local/lib/python3.14/site-packages/setuptools-*.dist-info \
           /usr/local/lib/python3.14/site-packages/pkg_resources \
           /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.14

USER 1000:1000

# Note for readOnlyRootFilesystem deployments: /tmp must stay writable (mount
# an emptyDir there). FastAPI spools an uploaded cover into a
# SpooledTemporaryFile that rolls over to a real file in TMPDIR once it
# outgrows its buffer, so cover uploads fail without it. Nothing else needs a
# writable path outside DATA_DIR. Everything else under /app is root's, and each
# stage that ships files there takes write from group and other, as the LICENSE
# line does for the one file copied straight in. The venv and the sources are both
# precompiled at build time, so the process never needs to write beside them.

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
