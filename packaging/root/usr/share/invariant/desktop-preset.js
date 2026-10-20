// Invariant 0.3 fresh-profile preset. Does not remove panels or widgets.
(function () {
    var ds = desktops();
    var ps = panels();
    if (!ds.length || !ps.length) {
        print("INVARIANT_PRESET_RETRY");
        return;
    }
    for (var i = 0; i < ds.length; ++i) {
        ds[i].wallpaperPlugin = "org.kde.image";
        ds[i].currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
        ds[i].writeConfig("Image", "file:///usr/share/wallpapers/InvariantField/contents/images/3840x2160.png");
    }
    var p = ps[0];
    p.location = "bottom";
    p.height = 48;
    p.hiding = "none";
    var widgets = p.widgets();
    for (var j = 0; j < widgets.length; ++j) {
        var w = widgets[j];
        if (w.type === "org.kde.plasma.kickoff" || w.type === "org.kde.plasma.kicker") {
            w.currentConfigGroup = ["General"];
            w.writeConfig("icon", "file:///usr/share/icons/hicolor/scalable/apps/invariant-center.svg");
        }
        if (w.type === "org.kde.plasma.icontasks" || w.type === "org.kde.plasma.taskmanager") {
            w.currentConfigGroup = ["General"];
            w.writeConfig("launchers", "applications:invariant-center.desktop,applications:invariant-launcher.desktop,applications:firefox-esr.desktop,applications:org.kde.dolphin.desktop,applications:invariant-terminal.desktop,applications:invariant-editor.desktop");
        }
    }
    print("INVARIANT_PRESET_OK");
    return "INVARIANT_PRESET_OK";
})();
