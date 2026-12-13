Name:           shlyuz
Version:        1.0.0
Release:        1%{?dist}
Summary:        OpenCode WARP and Throne VLESS desktop tunnel controller

License:        MIT
URL:            https://github.com/qubertuwu/shlyuz
Requires:       python3 >= 3.10, python3-gobject, webkit2gtk4.1, gtk3, curl

%description
Shlyuz is a native dark-mode desktop control console for OpenCode WARP (usque)
and Throne VLESS/Reality (sing-box) tunneling, IP rotation, and quota checks.

%install
mkdir -p %{buildroot}/usr/lib/shlyuz %{buildroot}/usr/bin %{buildroot}/usr/share/applications %{buildroot}/usr/share/icons/hicolor/scalable/apps
cp -a %{_sourcedir}/app %{buildroot}/usr/lib/shlyuz/
rm -rf %{buildroot}/usr/lib/shlyuz/app/ui/node_modules %{buildroot}/usr/lib/shlyuz/app/ui/src
cp -a %{_sourcedir}/warp %{buildroot}/usr/lib/shlyuz/
rm -rf %{buildroot}/usr/lib/shlyuz/warp/logs/*.log %{buildroot}/usr/lib/shlyuz/warp/bin/*
cp -a %{_sourcedir}/scripts %{buildroot}/usr/lib/shlyuz/
install -Dm755 %{_sourcedir}/shlyuz.sh %{buildroot}/usr/lib/shlyuz/shlyuz.sh
install -Dm755 %{_sourcedir}/opencode-warp.sh %{buildroot}/usr/lib/shlyuz/opencode-warp.sh
install -Dm755 %{_sourcedir}/stop-warp.sh %{buildroot}/usr/lib/shlyuz/stop-warp.sh
ln -sf /usr/lib/shlyuz/shlyuz.sh %{buildroot}/usr/bin/shlyuz
ln -sf /usr/lib/shlyuz/opencode-warp.sh %{buildroot}/usr/bin/opencode-warp
ln -sf /usr/lib/shlyuz/stop-warp.sh %{buildroot}/usr/bin/stop-opencode-warp
install -Dm644 %{_sourcedir}/app/icon.svg %{buildroot}/usr/share/icons/hicolor/scalable/apps/shlyuz.svg
cat > %{buildroot}/usr/share/applications/shlyuz.desktop <<'EOF'
[Desktop Entry]
Name=Шлюз (Shlyuz)
GenericName=OpenCode WARP & VLESS Tunnel
Comment=Инженерный пульт управления WARP и Throne VLESS для OpenCode
Exec=/usr/bin/shlyuz
Icon=shlyuz
Terminal=false
Type=Application
Categories=Network;Utility;Development;
EOF

%files
/usr/lib/shlyuz
/usr/bin/shlyuz
/usr/bin/opencode-warp
/usr/bin/stop-opencode-warp
/usr/share/applications/shlyuz.desktop
/usr/share/icons/hicolor/scalable/apps/shlyuz.svg
