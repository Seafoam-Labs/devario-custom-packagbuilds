# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard the versioned SONAME provisions of the fan-in ABI libraries in this tree.

Each recipe here publishes a shared object, so every bare `libfoo.so` provision it declares
must be paired with the `libfoo.so=N-64` form Shelly carries into `.PKGINFO`, and each pinned
form must be checked by the recipe's own ELF64/SONAME probe. The bare-only state is what let
the tree-sitter 0.27 break load an incompatible library, and a consumer that pins a provision
nothing published declares makes every isolated build root unresolvable.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Provisions read off the published archives with `readelf -d`, not derived from recipe text.
PINNED = {
    "acl": {"libacl.so": "libacl.so=1-64"},
    "attr": {"libattr.so": "libattr.so=1-64"},
    "audit": {"libaudit.so": "libaudit.so=1-64", "libauparse.so": "libauparse.so=0-64"},
    "gdbm": {
        "libgdbm.so": "libgdbm.so=6-64",
        "libgdbm_compat.so": "libgdbm_compat.so=4-64",
    },
    "krb5": {"libkrb5.so": "libkrb5.so=3-64"},
    "libbpf": {"libbpf.so": "libbpf.so=1-64"},
    "libcap": {"libcap.so": "libcap.so=2-64", "libpsx.so": "libpsx.so=2-64"},
    "libcap-ng": {
        "libcap-ng.so": "libcap-ng.so=0-64",
        "libdrop_ambient.so": "libdrop_ambient.so=0-64",
    },
    "libdeflate": {"libdeflate.so": "libdeflate.so=0-64"},
    "libnsl": {"libnsl.so": "libnsl.so=3-64"},
    "libunistring": {"libunistring.so": "libunistring.so=5-64"},
    "libverto": {
        "libverto.so": "libverto.so=1-64",
        "libverto-libevent.so": "libverto-libevent.so=1-64",
    },
    "oniguruma": {"libonig.so": "libonig.so=5-64"},
    "p11-kit": {"libp11-kit.so": "libp11-kit.so=0-64"},
    # Compiler support, numeric libraries, and language runtimes. Every value here
    # is the SONAME the published archive carries, read with `readelf -d`.
    "duktape": {
        "libduktape.so": "libduktape.so=207-64",
        "libduktaped.so": "libduktaped.so=207-64",
    },
    "fftw": {
        "libfftw3.so": "libfftw3.so=3-64",
        "libfftw3_omp.so": "libfftw3_omp.so=3-64",
        "libfftw3_threads.so": "libfftw3_threads.so=3-64",
        "libfftw3f.so": "libfftw3f.so=3-64",
        "libfftw3f_omp.so": "libfftw3f_omp.so=3-64",
        "libfftw3f_threads.so": "libfftw3f_threads.so=3-64",
        "libfftw3l.so": "libfftw3l.so=3-64",
        "libfftw3l_omp.so": "libfftw3l_omp.so=3-64",
        "libfftw3l_threads.so": "libfftw3l_threads.so=3-64",
        "libfftw3q.so": "libfftw3q.so=3-64",
        "libfftw3q_omp.so": "libfftw3q_omp.so=3-64",
        "libfftw3q_threads.so": "libfftw3q_threads.so=3-64",
        "libfftw3_mpi.so": "libfftw3_mpi.so=3-64",
        "libfftw3f_mpi.so": "libfftw3f_mpi.so=3-64",
        "libfftw3l_mpi.so": "libfftw3l_mpi.so=3-64",
    },
    "gtest": {
        "libgmock.so": "libgmock.so=1.18.0-64",
        "libgmock_main.so": "libgmock_main.so=1.18.0-64",
        "libgtest.so": "libgtest.so=1.18.0-64",
        "libgtest_main.so": "libgtest_main.so=1.18.0-64",
    },
    "jemalloc": {"libjemalloc.so": "libjemalloc.so=2-64"},
    "libedit": {"libedit.so": "libedit.so=0-64"},
    "libisl": {"libisl.so": "libisl.so=23-64"},
    "pahole": {
        "libdwarves.so": "libdwarves.so=1-64",
        "libdwarves_emit.so": "libdwarves_emit.so=1-64",
        "libdwarves_reorganize.so": "libdwarves_reorganize.so=1-64",
    },
    "pcre": {
        "libpcre.so": "libpcre.so=1-64",
        "libpcre16.so": "libpcre16.so=0-64",
        "libpcre32.so": "libpcre32.so=0-64",
        "libpcreposix.so": "libpcreposix.so=0-64",
        "libpcrecpp.so": "libpcrecpp.so=0-64",
    },
    "shaderc": {"libshaderc_shared.so": "libshaderc_shared.so=1-64"},
    "tomlplusplus": {"libtomlplusplus.so": "libtomlplusplus.so=3-64"},
    "yaml-cpp": {"libyaml-cpp.so": "libyaml-cpp.so=0.9-64"},
    "yyjson": {"libyyjson.so": "libyyjson.so=0-64"},
    "zeromq": {"libzmq.so": "libzmq.so=5-64"},
    # Storage, boot, and installer path. libdevmapper is published under lvm2's
    # device-mapper output, libbd_* under the matching libblockdev output.
    "cryptsetup": {"libcryptsetup.so": "libcryptsetup.so=12-64"},
    "e2fsprogs": {
        "libcom_err.so": "libcom_err.so=2-64",
        "libe2p.so": "libe2p.so=2-64",
        "libext2fs.so": "libext2fs.so=2-64",
        "libss.so": "libss.so=2-64",
    },
    "efivar": {
        "libefiboot.so": "libefiboot.so=1-64",
        "libefisec.so": "libefisec.so=1-64",
        "libefivar.so": "libefivar.so=1-64",
    },
    "f2fs-tools": {
        "libf2fs.so": "libf2fs.so=11-64",
        "libf2fs_format.so": "libf2fs_format.so=10-64",
    },
    "kmod": {"libkmod.so": "libkmod.so=2-64"},
    "libblockdev": {
        "libbd_utils.so": "libbd_utils.so=3-64",
        "libblockdev.so": "libblockdev.so=3-64",
        "libbd_btrfs.so": "libbd_btrfs.so=3-64",
        "libbd_crypto.so": "libbd_crypto.so=3-64",
        "libbd_dm.so": "libbd_dm.so=3-64",
        "libbd_fs.so": "libbd_fs.so=3-64",
        "libbd_loop.so": "libbd_loop.so=3-64",
        "libbd_lvm.so": "libbd_lvm.so=3-64",
        "libbd_lvm-dbus.so": "libbd_lvm-dbus.so=3-64",
        "libbd_mdraid.so": "libbd_mdraid.so=3-64",
        "libbd_mpath.so": "libbd_mpath.so=3-64",
        "libbd_nvdimm.so": "libbd_nvdimm.so=3-64",
        "libbd_nvme.so": "libbd_nvme.so=3-64",
        "libbd_part.so": "libbd_part.so=3-64",
        "libbd_smart.so": "libbd_smart.so=3-64",
        "libbd_smartmontools.so": "libbd_smartmontools.so=3-64",
        "libbd_swap.so": "libbd_swap.so=3-64",
    },
    "lvm2": {
        "libdevmapper.so": "libdevmapper.so=1.02-64",
        "libdevmapper-event.so": "libdevmapper-event.so=1.02-64",
    },
    "udisks2": {"libudisks2.so": "libudisks2.so=0-64"},
    # util-linux-libs carries the two pins its storage and GObject consumers name. libblkid.so
    # and libfdisk.so stay unpinned here, so they remain listed below until their own bump.
    "util-linux": {
        "libmount.so": "libmount.so=1-64",
        "libuuid.so": "libuuid.so=1-64",
    },
    # No provision of their own, but every .so they depend on is pinned above or
    # by a published provider, so their depends belong in this guard too.
    "efibootmgr": {},
    "parted": {},
    "squashfs-tools": {},
    "thin-provisioning-tools": {},
    # Network, PKI, and cryptography. libnm is published by networkmanager's libnm output and
    # libbluetooth.so by bluez's bluez-libs output; iptables declares its four libraries in both
    # of its outputs, so the probe runs in the _package() helper both of them call.
    "bluez": {"libbluetooth.so": "libbluetooth.so=3-64"},
    "iptables": {
        "libip4tc.so": "libip4tc.so=2-64",
        "libip6tc.so": "libip6tc.so=2-64",
        "libipq.so": "libipq.so=0-64",
        "libxtables.so": "libxtables.so=12-64",
    },
    "libnghttp2": {"libnghttp2.so": "libnghttp2.so=14-64"},
    # The 32-bit provider publishes the ELF32 form beside libnghttp2's 64-bit one.
    "lib32-libnghttp2": {"libnghttp2.so": "libnghttp2.so=14-32"},
    # The 32-bit providers below publish the ELF32 provisions their lib32 consumers
    # name, read off the published archives with `readelf -d`.
    "lib32-gnutls": {
        "libgnutls.so": "libgnutls.so=30-32",
        "libgnutlsxx.so": "libgnutlsxx.so=30-32",
    },
    "lib32-krb5": {
        "libgssapi_krb5.so": "libgssapi_krb5.so=2-32",
        "libkrb5.so": "libkrb5.so=3-32",
    },
    "lib32-libidn2": {"libidn2.so": "libidn2.so=0-32"},
    "lib32-libnghttp3": {"libnghttp3.so": "libnghttp3.so=9-32"},
    "lib32-libngtcp2": {
        "libngtcp2.so": "libngtcp2.so=16-32",
        "libngtcp2_crypto_gnutls.so": "libngtcp2_crypto_gnutls.so=8-32",
        "libngtcp2_crypto_ossl.so": "libngtcp2_crypto_ossl.so=0-32",
    },
    "lib32-libpng": {"libpng16.so": "libpng16.so=16-32"},
    "lib32-libpsl": {"libpsl.so": "libpsl.so=5-32"},
    "lib32-libssh2": {"libssh2.so": "libssh2.so=1-32"},
    "lib32-libtasn1": {"libtasn1.so": "libtasn1.so=6-32"},
    "lib32-p11-kit": {"libp11-kit.so": "libp11-kit.so=0-32"},
    "lib32-nettle": {
        "libnettle.so": "libnettle.so=9-32",
        "libhogweed.so": "libhogweed.so=7-32",
    },
    "lib32-openssl": {
        "libcrypto.so": "libcrypto.so=3-32",
        "libssl.so": "libssl.so=3-32",
    },
    "lib32-zstd": {"libzstd.so": "libzstd.so=1-32"},
    "libnice": {"libnice.so": "libnice.so=10-64"},
    "libnl": {
        "libnl-3.so": "libnl-3.so=200-64",
        "libnl-cli-3.so": "libnl-cli-3.so=200-64",
        "libnl-genl-3.so": "libnl-genl-3.so=200-64",
        "libnl-idiag-3.so": "libnl-idiag-3.so=200-64",
        "libnl-nf-3.so": "libnl-nf-3.so=200-64",
        "libnl-route-3.so": "libnl-route-3.so=200-64",
        "libnl-xfrm-3.so": "libnl-xfrm-3.so=200-64",
    },
    "libpcap": {"libpcap.so": "libpcap.so=1-64"},
    "libsodium": {"libsodium.so": "libsodium.so=26-64"},
    "libssh": {"libssh.so": "libssh.so=4-64"},
    "libteam": {
        "libteam.so": "libteam.so=5-64",
        "libteamdctl.so": "libteamdctl.so=0-64",
    },
    "networkmanager": {"libnm.so": "libnm.so=0-64"},
    "npth": {"libnpth.so": "libnpth.so=0-64"},
    # No provision of their own here either, but every .so depend names a versioned
    # provision its provider publishes.
    "dbus-broker": {},
    "gnupg": {},
    "gnutls": {},
    "openldap": {},
    "pinentry": {},
    # Audio codecs and DSP libraries. `serd`, `zix` and `ncurses` carry the provisions
    # their consumers name, and `alsa-lib` already published both of its pins.
    # `rubberband` also ships `librubberband-jni.so`, whose own SONAME carries no
    # version, so it has no versioned form to declare.
    "alsa-lib": {
        "libasound.so": "libasound.so=2-64",
        "libatopology.so": "libatopology.so=2-64",
    },
    "flac": {"libFLAC.so": "libFLAC.so=14-64", "libFLAC++.so": "libFLAC++.so=11-64"},
    "lame": {"libmp3lame.so": "libmp3lame.so=0-64"},
    "libbs2b": {"libbs2b.so": "libbs2b.so=0-64"},
    "libexsid": {"libexsid.so": "libexsid.so=2-64"},
    "libfdk-aac": {"libfdk-aac.so": "libfdk-aac.so=2-64"},
    "libfreeaptx": {"libfreeaptx.so": "libfreeaptx.so=0-64"},
    "liblc3": {"liblc3.so": "liblc3.so=1-64"},
    "libldac": {
        "libldacBT_abr.so": "libldacBT_abr.so=2-64",
        "libldacBT_enc.so": "libldacBT_enc.so=2-64",
    },
    "libogg": {"libogg.so": "libogg.so=0-64"},
    "libopenmpt": {"libopenmpt.so": "libopenmpt.so=0-64"},
    "libresidfp": {"libresidfp.so": "libresidfp.so=0-64"},
    "libsamplerate": {"libsamplerate.so": "libsamplerate.so=0-64"},
    "libsidplayfp": {
        "libsidplayfp.so": "libsidplayfp.so=7-64",
        "libstilview.so": "libstilview.so=0-64",
    },
    "libvorbis": {
        "libvorbis.so": "libvorbis.so=0-64",
        "libvorbisenc.so": "libvorbisenc.so=2-64",
        "libvorbisfile.so": "libvorbisfile.so=3-64",
    },
    "mpg123": {
        "libmpg123.so": "libmpg123.so=0-64",
        "libout123.so": "libout123.so=0-64",
        "libsyn123.so": "libsyn123.so=0-64",
    },
    "ncurses": {
        "libncurses++w.so": "libncurses++w.so=6-64",
        "libformw.so": "libformw.so=6-64",
        "libmenuw.so": "libmenuw.so=6-64",
        "libpanelw.so": "libpanelw.so=6-64",
        "libncursesw.so": "libncursesw.so=6-64",
    },
    "opencore-amr": {
        "libopencore-amrnb.so": "libopencore-amrnb.so=0-64",
        "libopencore-amrwb.so": "libopencore-amrwb.so=0-64",
    },
    "opus": {"libopus.so": "libopus.so=0-64"},
    "orc": {
        "liborc-0.4.so": "liborc-0.4.so=0-64",
        "liborc-test-0.4.so": "liborc-test-0.4.so=0-64",
    },
    "rtaudio": {"librtaudio.so": "librtaudio.so=7-64"},
    "rubberband": {"librubberband.so": "librubberband.so=3-64"},
    "sbc": {"libsbc.so": "libsbc.so=1-64"},
    "sdl_image": {"libSDL_image-1.2.so": "libSDL_image-1.2.so=0-64"},
    "serd": {"libserd-0.so": "libserd-0.so=0-64"},
    "sndio": {"libsndio.so": "libsndio.so=7-64"},
    "speex": {"libspeex.so": "libspeex.so=1-64"},
    "sord": {"libsord-0.so": "libsord-0.so=0-64"},
    "sratom": {"libsratom-0.so": "libsratom-0.so=0-64"},
    "vamp-plugin-sdk": {
        "libvamp-hostsdk.so": "libvamp-hostsdk.so=3-64",
        "libvamp-sdk.so": "libvamp-sdk.so=2-64",
    },
    "zix": {"libzix-0.so": "libzix-0.so=0-64"},
    # No provision of their own, but every .so depend names a pinned provider.
    "alsa-utils": {},
    # Video, imaging, and graphics codecs. Here too every value is the SONAME the
    # published archive carries, except `libopenslide.so=1` and `libdicom.so=1`:
    # neither has published yet, so their pins come from the upstream meson ABI
    # version (`abi_version`/`soversion`), and Arch already publishes
    # libopenslide.so=1-64. add-determinism ships no library but pins its zlib
    # depend, and libass and libbluray pin the published freetype2 provision.
    # The librsvg pair is written literal because the guard reads recipe text.
    "add-determinism": {},
    "dav1d": {"libdav1d.so": "libdav1d.so=7-64"},
    "l-smash": {"liblsmash.so": "liblsmash.so=2-64"},
    "libass": {"libass.so": "libass.so=9-64"},
    "libbluray": {"libbluray.so": "libbluray.so=4-64"},
    "libdicom": {"libdicom.so": "libdicom.so=1-64"},
    "libdovi": {"libdovi.so": "libdovi.so=3-64"},
    "libexif": {"libexif.so": "libexif.so=12-64"},
    "libheif": {"libheif.so": "libheif.so=1-64"},
    "libinih": {
        "libinih.so": "libinih.so=0-64",
        "libINIReader.so": "libINIReader.so=0-64",
    },
    "libjxl": {
        "libjxl.so": "libjxl.so=0.13-64",
        "libjxl_cms.so": "libjxl_cms.so=0.13-64",
        "libjxl_threads.so": "libjxl_threads.so=0.13-64",
    },
    "libplacebo": {"libplacebo.so": "libplacebo.so=387-64"},
    "librsvg": {"librsvg-2.so": "librsvg-2.so=2-64"},
    "libvips": {
        "libvips.so": "libvips.so=42-64",
        "libvips-cpp.so": "libvips-cpp.so=42-64",
    },
    "libvpl": {"libvpl.so": "libvpl.so=2-64"},
    "libva": {
        "libva.so": "libva.so=2-64",
        "libva-drm.so": "libva-drm.so=2-64",
        "libva-glx.so": "libva-glx.so=2-64",
        "libva-wayland.so": "libva-wayland.so=2-64",
        "libva-x11.so": "libva-x11.so=2-64",
    },
    "libvpx": {"libvpx.so": "libvpx.so=12-64"},
    "openh264": {"libopenh264.so": "libopenh264.so=8-64"},
    "openslide": {"libopenslide.so": "libopenslide.so=1-64"},
    "rav1e": {"librav1e.so": "librav1e.so=0.8-64"},
    "vid.stab": {"libvidstab.so": "libvidstab.so=1.2-64"},
    "xvidcore": {"libxvidcore.so": "libxvidcore.so=4-64"},
    "zimg": {"libzimg.so": "libzimg.so=2-64"},
    "graphicsmagick": {
        "libGraphicsMagick.so": "libGraphicsMagick.so=3-64",
        "libGraphicsMagickWand.so": "libGraphicsMagickWand.so=2-64",
        "libGraphicsMagick++.so": "libGraphicsMagick++.so=12-64",
    },
    # GObject, GTK, Qt, and KDE bindings. Every value is the SONAME the published
    # archive carries, read with readelf -d. glibmm pins the libsigc++ provision
    # this batch publishes, and the gupnp trio pins the gssdp, gupnp and libsoup3
    # provisions the same stage publishes, provider before consumer.
    "gcr": {
        "libgck-1.so": "libgck-1.so=0-64",
        "libgcr-base-3.so": "libgcr-base-3.so=1-64",
        "libgcr-ui-3.so": "libgcr-ui-3.so=1-64",
    },
    "gcr-4": {
        "libgck-2.so": "libgck-2.so=2-64",
        "libgcr-4.so": "libgcr-4.so=4-64",
    },
    "glibmm": {
        "libglibmm-2.4.so": "libglibmm-2.4.so=1-64",
        "libgiomm-2.4.so": "libgiomm-2.4.so=1-64",
    },
    "graphene": {"libgraphene-1.0.so": "libgraphene-1.0.so=0-64"},
    # The libgirepository split output carries the provision gimp's expanded depend names.
    "gobject-introspection": {"libgirepository-1.0.so": "libgirepository-1.0.so=1-64"},
    "gssdp": {"libgssdp-1.6.so": "libgssdp-1.6.so=0-64"},
    "gupnp": {"libgupnp-1.6.so": "libgupnp-1.6.so=0-64"},
    "gupnp-igd": {"libgupnp-igd-1.6.so": "libgupnp-igd-1.6.so=0-64"},
    "libadwaita": {"libadwaita-1.so": "libadwaita-1.so=0-64"},
    "libcloudproviders": {"libcloudproviders.so": "libcloudproviders.so=0-64"},
    "libgee": {"libgee-0.8.so": "libgee-0.8.so=2-64"},
    "libgnomekbd": {
        "libgnomekbd.so": "libgnomekbd.so=8-64",
        "libgnomekbdui.so": "libgnomekbdui.so=8-64",
    },
    "libpanel": {"libpanel-1.so": "libpanel-1.so=1-64"},
    "libproxy": {"libproxy.so": "libproxy.so=1-64"},
    "libsigc++": {"libsigc-2.0.so": "libsigc-2.0.so=0-64"},
    "libsoup3": {"libsoup-3.0.so": "libsoup-3.0.so=0-64"},
    "sdbus-cpp": {"libsdbus-c++.so": "libsdbus-c++.so=2-64"},
    "tinysparql": {"libtinysparql-3.0.so": "libtinysparql-3.0.so=0-64"},
    # Language bindings, the Perl cluster, and arch=any data. libstemmer is the only
    # unpinned provision in that batch: the published archive's SONAME is
    # libstemmer.so.0, and the three consumers that name libstemmer name the package,
    # not the provision.
    "snowball": {"libstemmer.so": "libstemmer.so=0-64"},
    # System utilities, HID, and console. Every value here is the SONAME the published
    # archive carries, read with `readelf -d`, paired beside the bare name upstream declares.
    "gpm": {"libgpm.so": "libgpm.so=2-64"},
    # file 5.48-1 publishes libmagic.so=1-64, which is why util-linux names that form.
    "file": {"libmagic.so": "libmagic.so=1-64"},
    "hidapi": {
        "libhidapi-hidraw.so": "libhidapi-hidraw.so=0-64",
        "libhidapi-libusb.so": "libhidapi-libusb.so=0-64",
    },
    "lm_sensors": {"libsensors.so": "libsensors.so=5-64"},
    # polkit 128-2 pairs the pins udisks2 2.11.2-3 records; SONAMEs read off the
    # published 128-1 archive with `readelf -d`.
    "polkit": {
        "libpolkit-agent-1.so": "libpolkit-agent-1.so=0-64",
        "libpolkit-gobject-1.so": "libpolkit-gobject-1.so=0-64",
    },
    "pcsclite": {
        "libpcsclite.so": "libpcsclite.so=1-64",
        "libpcsclite_real.so": "libpcsclite_real.so=1-64",
        "libpcscspy.so": "libpcscspy.so=0-64",
    },
    # Application-layer imaging and document stacks. Every value here is the SONAME the
    # published archive carries, read with `readelf -d`, paired beside the bare name
    # upstream declares. gegl also ships libgegl-npd-0.4.so and libgegl-sc-0.4.so, whose
    # own SONAMEs carry no version, so they have no versioned form to declare. gexiv2 is
    # the pkgbase the gexiv2-common folder clones; its provision libgexiv2-0.16.so and
    # libgexiv2's libgexiv2.so belong to two different pkgbases and never cross-provide.
    "babl": {"libbabl-0.1.so": "libbabl-0.1.so=0-64"},
    "gegl": {"libgegl-0.4.so": "libgegl-0.4.so=0-64"},
    "gexiv2": {"libgexiv2-0.16.so": "libgexiv2-0.16.so=4-64"},
    "gmime3": {"libgmime-3.0.so": "libgmime-3.0.so=0-64"},
    "gspell": {"libgspell-1.so": "libgspell-1.so=3-64"},
    "libgexiv2": {"libgexiv2.so": "libgexiv2.so=2-64"},
    "xapian-core": {"libxapian.so": "libxapian.so=45-64"},
    # gegl 0.4.72-5 and gimp 3.2.8-2.2 carry libjasper.so=7-64 and libpoppler-glib.so=8-64
    # in their published archives: Shelly pinned the bare depends at build time, so the
    # providers must declare those forms. SONAMEs read with `readelf -d` on the published
    # archives. The poppler row is the poppler-glib output; its sibling .so provisions stay
    # bare because no published package names a versioned form of them.
    "jasper": {"libjasper.so": "libjasper.so=7-64"},
    "poppler": {"libpoppler-glib.so": "libpoppler-glib.so=8-64"},
    # Samba libraries. ldb 2:4.25.2-1 and smbclient record libtdb.so=1-64 and
    # libtevent.so=0-64, which their providers published bare. SONAMEs read with
    # `readelf -d` on the published archives.
    "tevent": {"libtevent.so": "libtevent.so=0-64"},
    "tdb": {"libtdb.so": "libtdb.so=1-64"},
    # Small single-purpose libraries. nettle3 keeps nettle's 3.x SONAMEs, read off
    # the published archive: libnettle.so.8 and libhogweed.so.6, not the 9/7 pair
    # the owned nettle 4.0 declares beside it.
    "nettle3": {
        "libnettle.so": "libnettle.so=8-64",
        "libhogweed.so": "libhogweed.so=6-64",
    },
    # Virtualization and the GTK 3 stack. qemu 11.1.4 records the versioned form of eight
    # provisions whose providers published only the bare name, which left the whole split
    # uninstallable: libxdp alone gates twenty qemu-system-* outputs. Every value here is the
    # SONAME the published archive carries, read with `readelf -d`. brltty pairs
    # libbrlapi.so=0.8-64 for qemu-chardev-baum but keeps its own ten bare .so depends,
    # so the consumer-depends check skips it (see DEPENDS_EXEMPT).
    "brltty": {"libbrlapi.so": "libbrlapi.so=0.8-64"},
    "gdk-pixbuf2": {"libgdk_pixbuf-2.0.so": "libgdk_pixbuf-2.0.so=0-64"},
    "gtk3": {
        "libgailutil-3.so": "libgailutil-3.so=0-64",
        "libgdk-3.so": "libgdk-3.so=0-64",
        "libgtk-3.so": "libgtk-3.so=0-64",
    },
    "libcbor": {"libcbor.so": "libcbor.so=0.15-64"},
    "spice": {"libspice-server.so": "libspice-server.so=1-64"},
    "vte3": {
        "libvte-2.91.so": "libvte-2.91.so=0-64",
        "libvte-2.91-gtk4.so": "libvte-2.91-gtk4.so=0-64",
    },
    "xdp-tools": {"libxdp.so": "libxdp.so=1-64"},
    # Protobuf publishes three SONAME families; the recipe checks these pins
    # against the 37.1 ELF SONAMEs with readelf -d.
    "protobuf": {
        "libprotoc.so": "libprotoc.so=37.1.0-64",
        "libprotobuf.so": "libprotobuf.so=37.1.0-64",
        "libprotobuf-lite.so": "libprotobuf-lite.so=37.1.0-64",
    },
}

# The lib32 providers, openh264, rtaudio, sdl_image and the libsidplayfp trio live in
# devario-libs, and graphicsmagick lives in devario-entertainment; the guard follows the
# recipe, not the group.
# libcbor, spice and vte3 join the devario-libs set, while xdp-tools and brltty live in
# devario-utilities.
GROUP = {
    "lib32-gnutls": "devario-libs",
    "lib32-libnghttp2": "devario-libs",
    "lib32-krb5": "devario-libs",
    "lib32-libidn2": "devario-libs",
    "lib32-libnghttp3": "devario-libs",
    "lib32-libngtcp2": "devario-libs",
    "lib32-libpng": "devario-libs",
    "lib32-libpsl": "devario-libs",
    "lib32-libssh2": "devario-libs",
    "lib32-libtasn1": "devario-libs",
    "lib32-p11-kit": "devario-libs",
    "lib32-nettle": "devario-libs",
    "lib32-openssl": "devario-libs",
    "lib32-zstd": "devario-libs",
    "openh264": "devario-libs",
    "rtaudio": "devario-libs",
    "sdl_image": "devario-libs",
    "libexsid": "devario-libs",
    "libresidfp": "devario-libs",
    "libsidplayfp": "devario-libs",
    "graphicsmagick": "devario-entertainment",
    "libgee": "devario-libs",
    "libheif": "devario-libs",
    "babl": "devario-libs",
    "gegl": "devario-libs",
    "poppler": "devario-libs",
    "gexiv2": "devario-libs",
    "gmime3": "devario-libs",
    "gspell": "devario-libs",
    "libgexiv2": "devario-libs",
    "xapian-core": "devario-libs",
    "nettle3": "devario-libs",
    "tevent": "devario-libs",
    "tdb": "devario-libs",
    "libcbor": "devario-libs",
    "spice": "devario-libs",
    "vte3": "devario-libs",
    "xdp-tools": "devario-utilities",
    "brltty": "devario-utilities",
    "protobuf": "devario-libs",
}

# brltty 6.9.1-4 pairs libbrlapi.so=0.8-64, but its ten bare .so depends stay bare because
# the published archive records them; libicuuc.so in particular must not name 78-64 while
# the tree's icu already declares the 79 provision. Its provision and probe are still
# guarded; only the consumer-depends check skips it.
# libheif 1.23.7-2 and gobject-introspection 1.86.0-4 (its libgirepository output) likewise
# pair the versioned provision gimp names while their published archives record bare .so
# depends such as libaom.so, libgcc_s.so, libffi.so and libglib-2.0.so. Pinning those
# depends is a separate change, so only the consumer-depends check skips them.
DEPENDS_EXEMPT = {"brltty", "libheif", "gobject-introspection"}

# The gexiv2 row is served by the folder named after its row, gexiv2-common, because that
# split base's header output is what the repository database holds a row for.
FOLDER = {"gexiv2": "gexiv2-common"}

# A probe has to name a file the package really installs, which is not always the bare
# provision: SDL_image ships libSDL_image-1.2.so.0 and the libSDL_image.so linker name only.
PROBE_PATH = {"sdl_image": {"libSDL_image-1.2.so": "libSDL_image.so"}}

# Providers outside these recipes that publish only an unpinned provision, so a consumer here
# cannot name a versioned form of them without making itself uninstallable. util-linux-libs
# pinned libuuid.so in 2.42.4-3 and libmount.so in 2.42.4-4, which is what glib2 needs; its
# libblkid.so and libfdisk.so pins still own a recipe folder with no versioned provision,
# a separate change with its own pkgrel bump.
# nettle3's SONAMEs are libnettle.so.8 and libhogweed.so.6, and its import lands
# the pair as 3.10.2-3. devario-utilities/sequoia-sqv names libnettle.so and
# libhogweed.so bare today: its binary needs libnettle.so.8, so it switches to
# the 8/6 provisions once the nettle3 stage publishes, and must never name nettle
# 4.0's libnettle.so=9-64 / libhogweed.so=7-64, which ship a library it cannot load.
# vulkan-icd-loader 1.4.364-1 publishes only bare libvulkan.so, so libplacebo names it bare.
# gtk4 1:4.24.1-2 publishes only bare libgtk-4.so, so libadwaita names it bare and pinning
# gtk4 itself is a separate change on that recipe with its own pkgrel bump.
# gtk3 publishes libgdk-3.so=0-64 and libgtk-3.so=0-64 from 1:3.24.52-4 and gdk-pixbuf2
# publishes libgdk_pixbuf-2.0.so=0-64 from 2.44.8-4, so gspell and gegl name those pins from
# this batch; devario-core/gparted keeps naming the gtk3 pair bare until its own bump.
# exiv2 0.28.9-1 publishes only bare libexiv2.so, so gexiv2, libgexiv2 and gegl name it
# bare. jasper publishes libjasper.so=7-64 from 4.2.9-3 and poppler-glib publishes
# libpoppler-glib.so=8-64 from 26.11.0-2, so gegl names both pins.
UNPINNED_PROVIDERS = {
    "libvulkan.so",
    "libgtk-4.so",
    "libblkid.so",
    "libfdisk.so",
    "libexiv2.so",
}

ARRAY = re.compile(r"^(\s*)(\w+)(\+?)=\((.*?)\)", re.MULTILINE | re.DOTALL)
ELEMENT = re.compile(r"'[^']*'|\"[^\"]*\"|[^\s'\"#]+")


def strip_comments(text):
    """Drop what bash would read as a comment, so an array's annotations are not elements."""
    cleaned = []
    for line in text.splitlines():
        kept, quote = [], None
        for ch in line:
            if quote:
                if ch == quote:
                    quote = None
            elif ch in "'\"":
                quote = ch
            elif ch == "#" and (not kept or kept[-1].isspace()):
                break
            kept.append(ch)
        cleaned.append("".join(kept))
    return "\n".join(cleaned)


def braces(word):
    """Expand the bash brace form a PKGBUILD array may hold, as bash would."""
    parts = []
    i = 0
    while i < len(word):
        if word[i] == "{" and "}" in word[i:]:
            end = word.index("}", i)
            parts.append(word[i + 1 : end].split(","))
            i = end + 1
        else:
            parts.append(word[i])
            i += 1
    out = [""]
    for part in parts:
        choices = part if isinstance(part, list) else (part,)
        out = [head + choice for head in out for choice in choices]
    return out


def arrays(recipe, key):
    """Every assignment to `key` in the recipe, top level or inside a package_* function."""
    text = strip_comments((recipe / "PKGBUILD").read_text())
    found = []
    for match in ARRAY.finditer(text):
        if match.group(2) != key:
            continue
        for raw in ELEMENT.findall(match.group(4)):
            element = raw.strip("'\"")
            if element:
                found.extend(braces(element))
    return found


def recipes():
    for pkgbase in sorted(PINNED):
        group = GROUP.get(pkgbase, "devario-core")
        recipe = ROOT / group / FOLDER.get(pkgbase, pkgbase)
        name = f"{group}/{pkgbase}"
        assert (recipe / "PKGBUILD").is_file(), f"{name}/PKGBUILD is missing"
        assert (recipe / ".SRCINFO").is_file(), f"{name}/.SRCINFO is missing"
        yield name, recipe


def test_every_bare_provision_is_paired_with_its_versioned_form():
    for name, recipe in recipes():
        declared = arrays(recipe, "provides")
        for bare, pinned in PINNED[name.split("/")[1]].items():
            assert bare in declared, f"{name} dropped the bare {bare} provide"
            assert pinned in declared, f"{name} does not declare {pinned}"
        srcinfo = (recipe / ".SRCINFO").read_text()
        for pinned in PINNED[name.split("/")[1]].values():
            assert f"provides = {pinned}" in srcinfo, f"{name}/.SRCINFO is stale: no {pinned}"


def test_every_pinned_provision_has_a_matching_probe():
    for name, recipe in recipes():
        pkgbase = name.split("/")[1]
        text = (recipe / "PKGBUILD").read_text()
        for bare, pinned in PINNED[pkgbase].items():
            soname = f"{bare}.{pinned.split('=')[1].split('-')[0]}"
            probed = PROBE_PATH.get(pkgbase, {}).get(bare, bare)
            probe = re.search(
                r'_verify_soname\s+"?\$\{?pkgdir\}?[^"]*?/'
                + re.escape(probed)
                + r'"+\s+'
                + re.escape(soname)
                + r"\s*\|\|\s*return 1",
                text,
            )
            assert probe is not None, f"{name} declares {pinned} without probing {soname}"


def test_no_recipe_here_depends_on_an_unpinned_provision_it_can_pin():
    provided = {}
    for pins in PINNED.values():
        for bare, pinned in pins.items():
            bits = pinned.rsplit("-", 1)[1]
            provided.setdefault((bare, bits), set()).add(pinned)
    for name, recipe in recipes():
        pkgbase = name.split("/")[1]
        if pkgbase in DEPENDS_EXEMPT:
            continue
        bits = "32" if pkgbase.startswith("lib32-") else "64"
        for dep in arrays(recipe, "depends"):
            base = re.split(r"[=<>]", dep)[0]
            if not base.endswith(".so"):
                continue
            allowed = provided.get((base, bits))
            if allowed:
                assert dep in allowed, (
                    f"{name} depends on {dep}, while the pinned forms for {base} are "
                    f"{', '.join(sorted(allowed))}"
                )
                continue
            if "=" in dep:
                continue  # pinned against a provider that already declares the versioned form
            assert base in UNPINNED_PROVIDERS, (
                f"{name} depends on bare {base} with no pinned provider recorded for it"
            )
