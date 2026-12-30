%global nvver 610.43.03

Name: gpu-unlock
Version: 3.1.1
Release: 1%{?dist}
Summary: GeForce BF16 unlock before the NVIDIA driver loads
License: GPL-2.0-only
BuildArch: noarch
Source0: gpu-unlock-%{version}.tar.xz
Source1: https://download.nvidia.com/XFree86/NVIDIA-kernel-module-source/NVIDIA-kernel-module-source-%{nvver}.tar.xz
Source2: https://download.nvidia.com/XFree86/Linux-x86_64/%{nvver}/NVIDIA-Linux-x86_64-%{nvver}-no-compat32.run
# NVIDIA inputs stay out of the source RPM (it becomes a .nosrc.rpm).
NoSource: 1
NoSource: 2
BuildRequires: make
BuildRequires: gcc
BuildRequires: python3
BuildRequires: zstd

%description
Kernel module that unlocks GeForce BF16 throughput before the unmodified
NVIDIA driver binds, opted in on the kernel command line.

%package dkms
Summary: GeForce BF16 unlock kernel source
Requires: dkms
Requires: kmod
Requires(post): dkms
Requires(preun): dkms
Requires: gpu-unlock-firmware = %{version}-%{release}

%description dkms
DKMS source for gpu_unlock, loaded ahead of nvidia on every boot. It does
nothing unless gpu_unlock.targets= is on the kernel command line.

%package firmware
Summary: Locally generated pinned NVIDIA firmware for GPU unlock
License: LicenseRef-NVIDIA AND GPL-2.0-only

%description firmware
Firmware assets generated locally from verified upstream inputs.

%prep
sha256sum -c - <<EOF
7e118923c7a23edc36114d63273a46e3e04e9af98695a42203e7ac2dfe9fc1dc  %{SOURCE1}
e084451db730a6df29d3d74f655749c4d236e3c945f7d94b5205e84318fe2f90  %{SOURCE2}
EOF
%autosetup
test "$(cat VERSION)" = "%{version}"

%build
%make_build INPUTS=%{_sourcedir} ASSETS="$PWD/assets" firmware

%install
make DESTDIR=%{buildroot} ASSETS="$PWD/assets" \
    install-dkms install-firmware install-dracut

%files dkms
%license licenses/GPL-2.0.txt licenses/CMP40HX-MIT.txt licenses/NVIDIA-MIT.txt
%doc %{_datadir}/doc/gpu-unlock
%{_usrsrc}/gpu-unlock-%{version}
%{_prefix}/lib/dracut/dracut.conf.d/gpu-unlock.conf
%{_prefix}/lib/dracut/modules.d/91gpu-unlock-overrides
%{_prefix}/lib/gpu-unlock
%{_prefix}/lib/modprobe.d/gpu-unlock.conf
%{_prefix}/lib/systemd/system/gpu-unlock-overrides.service
%{_prefix}/lib/systemd/system/sysinit.target.wants/gpu-unlock-overrides.service
%{_prefix}/lib/firmware/nvidia/gpu-unlock

%files firmware
%defattr(0644,root,root,0755)
%license %{_defaultlicensedir}/gpu-unlock-firmware
%{_prefix}/lib/firmware/gpu-unlock

%post dkms
# Before 1.0.1 the old package kept its DKMS entry on upgrade; drop any
# other version while its source is still on disk.
for d in /var/lib/dkms/gpu-unlock/[0-9]*; do
    [ -d "$d" ] && [ "${d##*/}" != %{version} ] &&
        dkms remove -m gpu-unlock -v "${d##*/}" --all || :
done
dkms add -m gpu-unlock -v %{version} --rpm_safe_upgrade || :

%preun dkms
# On an upgrade to the same version --rpm_safe_upgrade keeps the entry;
# on any other upgrade the old version must go too.
if [ -d /var/lib/dkms/gpu-unlock/%{version} ]; then
    dkms remove -m gpu-unlock -v %{version} --all --rpm_safe_upgrade || :
fi

%posttrans dkms
# Build for every kernel that has headers, not just the running one: a
# kernel updated but not yet booted would otherwise boot without the
# module. Kernels installed later get it from the dkms kernel-install hook.
kernels=
for b in /lib/modules/*/build; do
    [ -d "$b" ] || continue
    k=${b%/build}; k=${k##*/}
    dkms build -m gpu-unlock -v %{version} -k "$k" --force && kernels="$kernels -k $k"
done
[ -n "$kernels" ] && dkms install -m gpu-unlock -v %{version} $kernels --force || :
# The initramfs has to carry gpu_unlock and its firmware so that it runs
# before nvidia. Fedora's and EPEL's dkms regenerate every image after an
# install (post_transaction in framework.conf); otherwise rebuild those of
# the kernels that can load it.
#
# Pass --force-drivers explicitly: when gpu_unlock is already loaded on the
# running kernel (any in-place upgrade), dracut's hostonly mode picks the
# module up as a loaded module and never runs the force_drivers drop-in, so
# the firmware is left out of the rebuilt image.
if command -v dracut >/dev/null &&
    ! grep -qs '^post_transaction=.*dracut' /etc/dkms/framework.conf \
        /etc/dkms/framework.conf.d/*.conf; then
    for d in /lib/modules/*/; do
        k=${d%/}; k=${k##*/}
        modinfo -k "$k" gpu_unlock >/dev/null 2>&1 &&
            dracut --force --kver "$k" --force-drivers gpu_unlock || :
    done
fi

%postun dkms
if [ "$1" -eq 0 ]; then
    rm -f /run/modprobe.d/gpu-unlock-ecc.conf
    # A kernel package's weak-modules run can still have linked another
    # kernel's build into its weak-updates; such a link now dangles and
    # makes dracut fail for that kernel.
    for l in /lib/modules/*/weak-updates/gpu_unlock.ko*; do
        [ -L "$l" ] || continue
        rm -f "$l"
        k=${l%/weak-updates/*}; depmod -a "${k##*/}" || :
    done
    # Rebuild every initramfs that still loads the removed module. dkms
    # remove may already have regenerated them, but only while the dracut
    # drop-in was still there.
    if command -v lsinitrd >/dev/null; then
        for d in /lib/modules/*/; do
            k=${d%/}; k=${k##*/}
            lsinitrd --kver "$k" 2>/dev/null | grep -q gpu_unlock &&
                dracut --force --kver "$k" || :
        done
    fi
fi

%changelog
* Wed Dec 30 2026 Zagitta <zetlon+github@gmail.com> - 3.1.1-1
- Add GA107 0x2584 (RTX 3050 6 GB desktop), TU106 0x1f09, 0x1f0a and
  0x1f0b, AD103 0x2730, AD104 0x2788 and 0x27a0, and GA107 0x25a9 to the
  card table.
- The module Makefile auto-detects LLVM=1 for Clang-built kernels from
  .config, so DKMS builds against those kernels no longer need a manual
  LLVM override.

* Sun Dec 06 2026 Zagitta <zetlon+github@gmail.com> - 3.1.0-1
- Take the fixes the field reported against 3.0.0: restoring a BAR1 size REBAR
  cannot express is a no-op instead of an aborted unlock, and memory decoding
  is put back on every exit of the resize, so a failed resize leaves the card
  readable instead of reading all-ones until the next power cycle.
- Preserve a GFW-published capacity smaller than the decoded range, which is
  what firmware that reserves framebuffer for itself publishes; the strict
  comparison aborted the default GeForce configuration on an 8 MiB
  reservation. Zero and above-range published sizes are still refused.
- Range-check os_code_off at the Falcon launch, and refuse a relink whose BAR0
  cannot hold WPR2_HI.
- gpu_unlock.bar1_max_exp caps the advertised BAR1 size ladder, for boards
  whose firmware already programmed a larger BAR1 than the ladder default.
- Include linux/umh.h explicitly on Linux 7.4 and newer, where kmod.h stopped
  pulling it in, so the DKMS build does not break there.
- AD106 0x2808 (RTX 4060), reported unlocked with +61% BF16 GEMM.

* Sun Nov 22 2026 Zagitta <zetlon+github@gmail.com> - 3.0.0-1
- Merge the upstream 3.0.0-beta line: CMP 170HX compute, PCIe Gen2, BAR1 and
  peer-to-peer support, ECC and VBIOS registry overrides delivered before the
  driver binds, GDDR and HBM temperatures over hwmon, an HBM clock governor,
  the GA100 and A100 power and core-clock ranges, unlocks restored at device
  resume, and release snapshots restricted to an explicit file list.
- Load gpu_unlock ahead of nvidia with a modprobe softdep in every initramfs,
  which replaces the load-order drop-in naming and the init-premount script.
- Carry the reported laptop SKUs on their family's existing assets: the TU104,
  TU106, GA103, GA106, GA107, AD103, AD104, AD106 and AD107 mobile ids.

* Tue Nov 17 2026 Zagitta <zetlon+github@gmail.com> - 2.5.0-1
- Carry the laptop SKUs the field measured, one table line each and on their
  family's existing assets: the success reports' TU106BM 0x1f50, GA107
  0x25a2, 0x25ac, 0x25ad and 0x25ed, AD103M 0x2717, AD104M 0x27e0 and AD107M
  0x28a1, and the pre-boot project's TU104M 0x1e93, TU104BM 0x1ed1, TU106M
  0x1f14 and 0x1f15 and GA107BM 0x25e2.

* Tue Nov 17 2026 Zagitta <zetlon+github@gmail.com> - 2.4.0-1
- Prepare the Booter and the Falcon loader of every selected card, not of
  every firmware bundle, so a family that shares another family's GSP boot
  gets its own Booter image in a mixed round.
- Derive the TU116 Booter, payload and family from the TU116 bindata of the
  pinned driver, and ship booter_load_tu116.bin. The die gets no card id:
  with its own Booter the transaction completes and the stock driver then
  refuses the card, so it is material only, as GA100 is.
- Make the TrueNAS kernel-headers gate's assertion fail the job; a pipeline
  beginning with ! is exempt from errexit, so it never could.
- Drop the apostrophes from the AUR publish prompts; bash parsed them as
  quotes inside ${VAR:?...} and left the script unparseable.

* Mon Nov 16 2026 Zagitta <zetlon+github@gmail.com> - 2.3.0-1
- Add a packager-free build and install path (make install-local) for
  distros with no native packager.
- Add TrueNAS SCALE, Guix System, rpm-ostree and NixOS support, and
  openSUSE packaging.
- Contain a late unlock failure with the success path's FLR, so a Booter
  that halts after the privileged writes leaves the card re-unlockable at
  the next boot instead of held until power off.
- Accept the NvU64-word bindata codegen of the newer NVIDIA source trees.
- Name the modules to dracut when rebuilding on install.

* Mon Nov 16 2026 Zagitta <zetlon+github@gmail.com> - 2.2.0-1
- Unlock Turing (TU102, TU104 and TU106) with the two-write chain: the
  Booter opens WPR_CFG_PLM and then the FEAT aperture, and the GSP launch
  tolerates a halted engine before the FWSEC v2 loader, settles after the
  GSP reset and polls the TU10x scrub in DMACTL.
- Add the GA103M RTX 3080 Ti Laptop id.
- Document unlocking for virtualized GPUs.
- Run the host unit tests of the parsers and the recipe table in CI, and
  assert all three initramfs-tools drop-ins in the package round-trip.

* Thu Nov 12 2026 Zagitta <zetlon+github@gmail.com> - 2.1.0-1
- Add GA107 and the reported GA106 and AD106 laptop SKUs.
- Pad Booter DMEM sizes to the Falcon DMA granularity.
- Build on kernels older than 5.16, which have no pci_dev_lock().
- Rebuild dracut initramfs images on Debian and Ubuntu too, and load
  gpu_unlock ahead of nvidia by naming the dracut drop-in
  00-gpu-unlock.conf.
- Add tools/bench_gemm.c.

* Tue Oct 27 2026 Zagitta <zetlon+github@gmail.com> - 2.0.0-1
- Add Turing and Ada Lovelace support.

* Mon Sep 28 2026 Zagitta <zetlon+github@gmail.com> - 1.1.0-1
- Initial release.
