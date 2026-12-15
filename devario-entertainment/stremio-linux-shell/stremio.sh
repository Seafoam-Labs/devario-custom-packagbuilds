#!/bin/bash

# The shell runs data/server.js with Node and reads its location from the
# environment; the private copy lives beside the binary in /usr/lib/stremio.
export SERVER_PATH=/usr/lib/stremio/server.js
# GTK 4.22 defaults to the Vulkan GSK renderer; compositing the OpenGL video
# GLArea through it multiplies playback CPU (upstream PR #108). Since 1.3.1 the
# binary no longer defaults GSK_RENDERER itself, so the launcher must; gl and
# opengl are the same renderer in GTK 4.22+.
export GSK_RENDERER="${GSK_RENDERER:-opengl}"
# Enable Intel ANV Vulkan video decode/encode, matching upstream's
# .cargo/config.toml. Other drivers ignore the variable.
export ANV_DEBUG="${ANV_DEBUG:-video-decode,video-encode}"
# D-Bus activation can start the service with a minimal environment; prefer the
# packaged node from /usr/bin over any user toolchain.
export PATH="/usr/bin${PATH:+:$PATH}"

exec /usr/lib/stremio/stremio "$@"
