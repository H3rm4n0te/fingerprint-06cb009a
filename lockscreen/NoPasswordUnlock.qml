/*
    SPDX-FileCopyrightText: 2022 David Edmundson <davidedmundson@kde.org>

    SPDX-License-Identifier: GPL-2.0-or-later
*/
import QtQuick 2.2

import org.kde.plasma.components 3.0 as PlasmaComponents3

import org.kde.breeze.components

SessionManagementScreen {
    focus: true
    PlasmaComponents3.Button {
        id: loginButton
        focus: true
        text: i18nd("plasma_shell_org.kde.plasma.desktop", "Unlock")
        icon.name: "unlock"
        onClicked: Qt.quit();
        Keys.onEnterPressed: clicked()
        Keys.onReturnPressed: clicked()
    }

    // --- Local patch (EyrieSec) -------------------------------------------
    // This screen is only ever shown after a SUCCESSFUL non-interactive auth
    // (e.g. fingerprint), so auto-unlock instead of making the user click the
    // superfluous "Unlock" button. Upstream KDE bug 497904 / 498042.
    // The button above is kept as a fallback. Original saved as
    // NoPasswordUnlock.qml.orig; a plasma-desktop upgrade may overwrite this
    // file — re-apply the patch if the extra click returns.
    Component.onCompleted: {
        forceActiveFocus();
        Qt.callLater(Qt.quit);
    }
}
