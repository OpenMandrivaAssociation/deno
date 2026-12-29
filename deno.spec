# git clone https://github.com/denoland/rusty_v8.git rusty_v8
# cd rusty_v8
# git checkout v158.0.0
# git submodule update --init --recursive
# rm -rf .git*
# cd ..
# tar -cJvf rusty_v8-158.0.0.tar.xz rusty_v8
# git clone https://github.com/denoland/deno.git deno
# cd deno
# git checkout v2.9.10
# cargo vendor
# rm -rf .git*
# cd ..
# tar -cJvf deno-VERSION-vendor.tar.xz deno

%global rusty_v8_ver 158.0.0

Name:		deno
Version:	2.9.10
Release:	1
Summary:	A secure runtime for JavaScript and TypeScript
License:	MIT & BSD-3-Clause
# deno is MIT, v8 is BSD
Group:		Development/Other
URL:		https://deno.com
# See git clone/checkout instructions above to create both source archives
Source0:	%{name}-%{version}-vendor.tar.xz
Source1:	rusty_v8-%{rusty_v8_ver}.tar.xz
Patch:    rusty_v8-158.0.0-skip-aarch64-debian-sysroot.patch

BuildRequires:	bindgen
BuildRequires:	cmake
BuildRequires:	git-core
BuildRequires:	gn >= 2660
BuildRequires:	clang-devel
BuildRequires:	lld
BuildRequires:	nodejs
BuildRequires:	ninja
BuildRequires:	python
BuildRequires:  python-clang
BuildRequires:	rust-packaging
BuildRequires:  rustfmt
BuildRequires:  egl-devel
BuildRequires:	pkgconfig(lcms2)
BuildRequires:	pkgconfig(libffi)
BuildRequires:	pkgconfig(sqlite3)
BuildRequires:	pkgconfig(zlib)
BuildRequires:	pkgconfig(libzstd)
BuildRequires:	pkgconfig(protobuf)
BuildRequires:  pkgconfig(libunwind-llvm)
BuildRequires:  pkgconfig(glib-2.0)
BuildRequires:  pkgconfig(dbus-1)
BuildRequires:  pkgconfig(libdeflate)
BuildRequires:  pkgconfig(liblzma)
BuildRequires:  pkgconfig(wayland-egl)

%description
Deno is a simple, modern and secure runtime for JavaScript and TypeScript
built on the V8 JavaScript engine and the Rust programming language.

%prep
%setup -q -a1 -n %{name}

pushd rusty_v8
%autopatch -p1
# The bootstrap (tools/rust_toolchain.py) skips its download when
# third_party/<dep>/.rusty_v8_version contains the URL it would fetch.
# Compute that URL from the in-tree v8_deps.py without any network access.
_url_for() {
  python3 - "$1" <<'PY'
import sys, platform
sys.path.insert(0, 'tools')
from v8_deps import deps
DIR = sys.argv[1]
host_os = platform.system().lower()
host_os = {'darwin': 'mac', 'windows': 'win'}.get(host_os, host_os)
host_cpu = platform.machine().lower()
host_cpu = {'x86_64': 'x64', 'aarch64': 'arm64'}.get(host_cpu, host_cpu)
dep = deps[DIR]
obj = next(o for o in dep['objects']
           if eval(o['condition'], {'host_os': host_os, 'host_cpu': host_cpu}))
print("https://storage.googleapis.com/%s/%s" % (dep['bucket'], obj['object_name']), end='')
PY
}

for _dep in third_party/rust-toolchain third_party/llvm-libclang; do
    _url=$(_url_for "$_dep")
    mkdir -p "$_dep"
    printf '%s' "$_url" > "$_dep/.rusty_v8_version"
done

# rust-toolchain: GN uses rust_sysroot_absolute=/usr (see EXTRA_GN_ARGS),
# but provide the Chromium-style layout as a fallback for anything that
# hardcodes //third_party/rust-toolchain.
_rust_sysroot=$(rustc --print sysroot)
mkdir -p third_party/rust-toolchain/bin \
         third_party/rust-toolchain/lib
ln -sf %{_bindir}/rustc   third_party/rust-toolchain/bin/rustc
ln -sf %{_bindir}/cargo   third_party/rust-toolchain/bin/cargo
ln -sf %{_bindir}/rustfmt third_party/rust-toolchain/bin/rustfmt
ln -sfn "$_rust_sysroot/lib/rustlib" third_party/rust-toolchain/lib/rustlib
rustc -V > third_party/rust-toolchain/VERSION
cp third_party/rust-toolchain/VERSION third_party/rust-toolchain/INSTALLED_VERSION
popd

cat >> Cargo.toml <<'EOF'

[patch.crates-io]
v8 = { path = 'rusty_v8' }
EOF

sed -i \
  -e 's/^__runtime_defaults = \[.*\]$/__runtime_defaults = []/' \
  -e '/^keyring =/s/, "vendored"//' \
  cli/Cargo.toml
grep -q '^__runtime_defaults = \[\]$' cli/Cargo.toml || { echo "ERROR: cli/Cargo.toml sed did not apply" >&2; exit 1; }

# Fix GN looking for chromium rust toolchain
sed -i \
  -e '/public_deps = \[ "\/\/third_party\/rust\/temporal_capi\/v0_2:lib" \]/d' \
  -e 's|//third_party/rust/chromium_crates_io/vendor/temporal_capi-v0_2/bindings/cpp|%{builddir}/deno/vendor/temporal_capi/bindings/cpp|' rusty_v8/third_party/rust/temporal_capi/BUILD.gn
sed -i '/":temporal_capi_include_dirs",/a\    ":temporal_capi_lib",' rusty_v8/third_party/rust/temporal_capi/BUILD.gn
# Prebuilt by cargo; needed by executables GN links itself
cat >> rusty_v8/third_party/rust/temporal_capi/BUILD.gn <<EOF

config("temporal_capi_lib") {
  lib_dirs = [ "%{builddir}/deno/target/release" ]
  libs = [ "temporal_capi" ]
}
EOF


%cargo_prep -v vendor


%build
export CFLAGS="${CFLAGS/_FORTIFY_SOURCE=3/_FORTIFY_SOURCE=2}"
export CXXFLAGS="${CXXFLAGS/_FORTIFY_SOURCE=3/_FORTIFY_SOURCE=2}"

_rustc_version=$(rustc --version | awk '{print $2}')

# Chromium's GN looks for the compiler builtins and the clang headers at
#   $clang_base_path/lib/clang/<ver>/{include,lib/<upstream-triple>/}
# OpenMandriva ships them in /usr/lib64/clang/<ver>/ and names the triple
# *-openmandriva-linux-gnu.  Build a staging root so every path GN derives
# from clang_base_path resolves.
_host_triple=$(clang -dumpmachine)                        # x86_64-openmandriva-linux-gnu
_upstream_triple=$(echo "$_host_triple" | sed 's/-openmandriva-/-unknown-/')
_clang_res=$(clang -print-resource-dir)                   # /usr/lib64/clang/23
_clang_ver=${_clang_res##*/}                              # 23
_clang_major=$_clang_ver

_clang_root=%{_builddir}/clang-root
rm -rf "$_clang_root"
mkdir -p "$_clang_root/bin" "$_clang_root/lib/clang/$_clang_ver/lib"
ln -s "$(readlink -f %{_bindir}/clang)"   "$_clang_root/bin/clang"
ln -s "$(readlink -f %{_bindir}/clang++)" "$_clang_root/bin/clang++"
ln -s "$_clang_res/include"               "$_clang_root/lib/clang/$_clang_ver/include"
for _d in "$_clang_res"/lib/*/; do
    _b=$(basename "$_d")
    [ "$_b" = "$_host_triple" ] && _b=$_upstream_triple
    ln -sfn "$_d" "$_clang_root/lib/clang/$_clang_ver/lib/$_b"
done

export CC=clang CXX=clang++ AR=%{_bindir}/ar NM=nm
export BUILD_CC=clang BUILD_CXX=clang++ BUILD_AR=%{_bindir}/ar BUILD_NM=nm
export V8_FROM_SOURCE=1
export CLANG_BASE_PATH="$_clang_root"
export GN=%{_bindir}/gn
export NINJA=%{_bindir}/ninja
export LIBCLANG_PATH=%{_libdir}

# GN's bindgen action resolves the bindgen/rustfmt binaries from
# $rust_bindgen_root/bin and libclang from $rust_bindgen_root/lib.
# We keep libclang in %{_libdir}, so build a root
# pointing at the system tools.
_bindgen_root=$(mktemp -d)
mkdir -p "$_bindgen_root/bin"
ln -s %{_bindir}/bindgen  "$_bindgen_root/bin/bindgen"
ln -s %{_bindir}/rustfmt  "$_bindgen_root/bin/rustfmt"
ln -s %{_libdir}          "$_bindgen_root/lib"

# EXTRA_GN_ARGS prevents the build from attempting to
# download build tools and by ensuring they are detected by GN
_libclang_so=$(ls %{_libdir}/libclang.so %{_libdir}/libclang.so.* 2>/dev/null | head -n1)
_clang_bindings_dir=$(python3 -c 'import clang, os; print(os.path.dirname(os.path.dirname(clang.__file__)))')
export EXTRA_GN_ARGS="custom_toolchain=\"//build/toolchain/linux/unbundle:default\" host_toolchain=\"//build/toolchain/linux/unbundle:default\" clang_version=\"${_clang_major}\" rust_sysroot_absolute=\"/usr\" rust_bindgen_root=\"$_bindgen_root\" rustc_version=\"${_rustc_version}\" use_sysroot=false v8_metagen_libclang_so=\"${_libclang_so}\" v8_metagen_libclang_bindings_dir=\"${_clang_bindings_dir}\""
export LCMS2_LIB_DIR=%{_libdir}
export LIBSQLITE3_SYS_USE_PKG_CONFIG=1
export ZSTD_SYS_USE_PKG_CONFIG=1
export CARGO_FEATURE_SYSTEM=1
export RUSTC_BOOTSTRAP=1
export CARGO_PROFILE_RELEASE_LTO=thin
export CARGO_BUILD_JOBS=4
export CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16

# cargo --offline flag not required on ABF, only for local builds
# Build temporal_capi as a staticlib first, then place it in the path that BUILD.rs expects
# This is a workaround for our current gn --version 2660
cargo rustc -p temporal_capi --offline --release --crate-type staticlib

cargo build --offline --release


%check
./target/release/deno run tests/testdata/run/002_hello.ts

%install
install -Dm755 target/release/deno %{buildroot}%{_bindir}/deno

mkdir -p %{buildroot}%{_datadir}/bash-completion/completions
./target/release/deno completions bash > %{buildroot}%{_datadir}/bash-completion/completions/%{name}
mkdir -p %{buildroot}%{_datadir}/zsh/site-functions
./target/release/deno completions zsh > %{buildroot}%{_datadir}/zsh/site-functions/_deno
mkdir -p %{buildroot}%{_datadir}/fish/vendor_completions.d
./target/release/deno completions fish > %{buildroot}%{_datadir}/fish/vendor_completions.d/%{name}.fish

%files
%{_bindir}/deno
%{_datadir}/bash-completion/completions/%{name}
%{_datadir}/zsh/site-functions/_deno
%{_datadir}/fish/vendor_completions.d/%{name}.fish
%license LICENSE.md
