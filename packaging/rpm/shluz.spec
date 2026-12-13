Name:           shluz
Version:        2.1.0
Release:        1%{?dist}
Summary:        Shluz — Native OpenCode VPN & subscription desktop client (64/32-bit)
BuildArch:      noarch

License:        MIT
Requires:       python3 >= 3.10, python3-gobject, webkit2gtk4.1, gtk3, curl

%description
Shluz is a lightweight monochrome desktop VPN client for OpenCode with system tray,
subscriptions, node health checks, live traffic telemetry, Cloudflare WARP IPv6 /64
rotation, and VLESS/Reality support. Architecture-independent for 64-bit and 32-bit Linux.

%install
mkdir -p %{buildroot}/usr/lib/shluz %{buildroot}/usr/bin %{buildroot}/usr/share/applications \
  %{buildroot}/usr/share/icons/hicolor/scalable/apps %{buildroot}/usr/share/icons/hicolor/256x256/apps
cp -a %{_sourcedir}/app %{buildroot}/usr/lib/shluz/
rm -rf %{buildroot}/usr/lib/shluz/app/ui/node_modules %{buildroot}/usr/lib/shluz/app/ui/src
cp -a %{_sourcedir}/warp %{buildroot}/usr/lib/shluz/
rm -rf %{buildroot}/usr/lib/shluz/warp/logs/*.log %{buildroot}/usr/lib/shluz/warp/bin/*
cp -a %{_sourcedir}/scripts %{buildroot}/usr/lib/shluz/
install -Dm755 %{_sourcedir}/shluz.sh %{buildroot}/usr/lib/shluz/shluz.sh
install -Dm755 %{_sourcedir}/stop-warp.sh %{buildroot}/usr/lib/shluz/stop-warp.sh
ln -sf /usr/lib/shluz/shluz.sh %{buildroot}/usr/bin/shluz
install -Dm644 %{_sourcedir}/app/icon.svg %{buildroot}/usr/share/icons/hicolor/scalable/apps/shluz.svg
install -Dm644 %{_sourcedir}/app/icon.png %{buildroot}/usr/share/icons/hicolor/256x256/apps/shluz.png
cat > %{buildroot}/usr/share/applications/shluz.desktop <<'EOF'
[Desktop Entry]
Name=Shluz
GenericName=OpenCode Tunnel Controller
Comment=WARP, VLESS/Reality & subscription manager for OpenCode
Exec=/usr/bin/shluz
Icon=shluz
Terminal=false
Type=Application
Categories=Network;Utility;Development;
StartupWMClass=shluz
EOF

%files
/usr/lib/shluz
/usr/bin/shluz
/usr/share/applications/shluz.desktop
/usr/share/icons/hicolor/scalable/apps/shluz.svg
/usr/share/icons/hicolor/256x256/apps/shluz.png
