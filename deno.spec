# git clone https://github.com/denoland/rusty_v8.git rusty_v8
# cd rusty_v8
# git checkout v150.4.0
# git submodule update --init --recursive
# rm -rf .git*
# cd ..
# tar -cJvf rusty_v8-150.4.0.tar.xz rusty_v8
# git clone https://github.com/denoland/deno.git deno
# cd deno
# git checkout v2.9.8
# cargo vendor
# rm -rf .git*
# cd ..
# tar -cJvf deno-VERSION-vendor.tar.xz deno

%global rusty_v8_ver 150.4.0

Name:		deno
Version:	2.9.8
Release:	1
Summary:	A secure runtime for JavaScript and TypeScript
License:	MIT
Group:		Development/Other
URL:		https://deno.com
# See git clone/checkout instructions above to create both source archives
Source0:	%{name}-%{version}-vendor.tar.xz
Source1:	rusty_v8-%{rusty_v8_ver}.tar.xz
# All patches are applied to rusty_v8
Patch:		compiler-rt-adjust-paths.patch
Patch:		deno-2.9.6-rust-system.patch
Patch:      rusty_v8-150.4.0-use-system-rust.patch
Patch:      rusty_v8-150.4.0-add-public-deps.patch
Patch:      rusty_v8-150.4.0-gn-edit-public-deps.patch
Patch:      rusty_v8-150.4.0-skip-aarch64-debian-sysroot.patch

BuildRequires:	bindgen
BuildRequires:	cmake
BuildRequires:	git-core
BuildRequires:	gn >= 2660
BuildRequires:	clang-devel
BuildRequires:	lld
BuildRequires:	nodejs
BuildRequires:	ninja
BuildRequires:	python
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
mkdir -p third_party/rust-toolchain/bin
ln -s %{_bindir}/rustc third_party/rust-toolchain/bin/rustc
popd

cat >> Cargo.toml <<'EOF'

[patch.crates-io]
v8 = { path = 'rusty_v8' }
EOF

# Keep the V8 backend while disabling Deno's self-upgrade and vendored zlib-ng
sed -i \
  -e '/^v8 = \[/s/"__runtime_defaults", //' \
  -e '/^keyring =/s/, "vendored"//' \
  cli/Cargo.toml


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

_clang_major=$(clang -dumpversion | cut -d. -f1)
_rustc_version=$(rustc --version | awk '{print $2}')

export CC=clang CXX=clang++ AR=%{_bindir}/ar NM=nm
export BUILD_CC=clang BUILD_CXX=clang++ BUILD_AR=%{_bindir}/ar BUILD_NM=nm
export V8_FROM_SOURCE=1
export CLANG_BASE_PATH=/usr
export GN=%{_bindir}/gn
export NINJA=%{_bindir}/ninja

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
export EXTRA_GN_ARGS="custom_toolchain=\"//build/toolchain/linux/unbundle:default\" host_toolchain=\"//build/toolchain/linux/unbundle:default\" clang_version=\"${_clang_major}\" rust_sysroot_absolute=\"/usr\" rust_bindgen_root=\"$_bindgen_root\" rustc_version=\"${_rustc_version}\" use_sysroot=false"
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

install -Dm644 LICENSE.md -t %{buildroot}%{_licensedir}/%{name}/

%files
%{_bindir}/deno
%{_datadir}/bash-completion/completions/%{name}
%{_datadir}/zsh/site-functions/_deno
%{_datadir}/fish/vendor_completions.d/%{name}.fish
%license LICENSE.md
