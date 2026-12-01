#!/usr/bin/env python3
"""Patch LiveContainer source tree with:
1. Auto-Convert New Apps to Shared App (default ON, persisted in LCUtils.appGroupUserDefault)
2. One-click "Convert All Private Apps to Shared" action in Settings -> Multiple LiveContainers
3. Shared atomic conversion helper LCAppModel.convertToSharedApp(sharedModel:) protecting built-in SideStore
4. Delete private and shared apps from the primary LiveContainer long-press menu and Settings
5. Overwrite-upgrade an already installed bundle id while keeping user data and shared state
6. 100% Simplified Chinese (zh-Hans) localization coverage in Resources/Localizable.xcstrings
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def patch_file(path: Path, replacements: list[tuple[str, str]]) -> None:
    raw = path.read_text(encoding="utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    text = raw.replace("\r\n", "\n")

    for idx, (target, replacement) in enumerate(replacements, 1):
        count = text.count(target)
        if count != 1:
            raise RuntimeError(
                f"[{path}] replacement #{idx} expected 1 occurrence, found {count}.\n"
                f"Target snippet:\n{target[:240]}"
            )
        text = text.replace(target, replacement, 1)

    path.write_text(text.replace("\n", newline), encoding="utf-8")
    print(f"Patched: {path}")


def patch_utils_extensions(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Utilities/LCUtilsExtensions.swift"
    target = """extension LCUtils {
    public static let appGroupUserDefault = UserDefaults.init(suiteName: LCSharedUtils.appGroupID()) ?? UserDefaults.standard"""

    replacement = """extension LCUtils {
    public static let appGroupUserDefault = UserDefaults.init(suiteName: LCSharedUtils.appGroupID()) ?? UserDefaults.standard
    public static let autoConvertToSharedAppKey = "LCAutoConvertToSharedApp"

    public static var isAutoConvertToSharedAppEnabled: Bool {
        if appGroupUserDefault.object(forKey: autoConvertToSharedAppKey) == nil {
            return true
        }
        return appGroupUserDefault.bool(forKey: autoConvertToSharedAppKey)
    }

    public static var canUseSharedApps: Bool {
        return (LCUtils.isAppGroupAltStoreLike() || LCUtils.store() == .ADP)
            && LCPath.lcGroupDocPath.standardizedFileURL != LCPath.docPath.standardizedFileURL
    }"""

    patch_file(path, [(target, replacement)])


def patch_app_model(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Models/LCAppModel.swift"
    target = """    static func copy(fromApp: LCAppModel, toAppInfo: LCAppInfo) {"""

    replacement = """    var isBuiltInSideStore: Bool {
        if appInfo is BuiltInSideStoreAppInfo {
            return true
        }
        if appInfo.relativeBundlePath == "builtinSideStore" {
            return true
        }
        if let bundlePath = appInfo.bundlePath() {
            let standardizedBundle = URL(fileURLWithPath: bundlePath).standardizedFileURL.path
            let standardizedMain = Bundle.main.bundleURL.standardizedFileURL.path
            if standardizedBundle.hasPrefix(standardizedMain) {
                return true
            }
        }
        return false
    }

    @MainActor
    func convertToSharedApp(sharedModel: SharedModel) throws {
        guard !isBuiltInSideStore else {
            throw "lc.settings.multiLC.cannotConvertBuiltinSideStore".loc
        }
        guard !uiIsShared && !appInfo.isShared else {
            return
        }
        guard LCUtils.canUseSharedApps else {
            throw "lc.settings.multiLC.sharedAppUnavailable".loc
        }
        guard !isAppRunning else {
            throw "lc.container.inUse".loc
        }
        guard let bundlePath = appInfo.bundlePath(),
              let relativeBundlePath = appInfo.relativeBundlePath,
              !relativeBundlePath.isEmpty else {
            throw "lc.appList.appInfoInitError".loc
        }

        for container in appInfo.containers {
            if let runningLC = LCSharedUtils.getContainerUsingLCScheme(withFolderName: container.folderName) {
                throw String.localizedStringWithFormat("lc.appSettings.appOpenInOtherLc %@ %@".loc, runningLC, runningLC)
            }
        }

        try LCPath.ensureAppGroupPaths()

        let destBundleURL = LCPath.lcGroupBundlePath.appendingPathComponent(relativeBundlePath)
        let fm = FileManager.default
        if fm.fileExists(atPath: destBundleURL.path) {
            let sourceURL = URL(fileURLWithPath: bundlePath).standardizedFileURL
            if sourceURL.path == destBundleURL.standardizedFileURL.path {
                appInfo.isShared = true
                uiIsShared = true
                return
            }
            let ownedByOther = (sharedModel.apps + sharedModel.hiddenApps).contains { other in
                other !== self && other.appInfo.bundlePath() == destBundleURL.path
            }
            if ownedByOther {
                throw "lc.appUpgrade.destExists".loc
            }
            try fm.removeItem(at: destBundleURL)
        }
        var moves: [(URL, URL)] = []
        moves.append((
            URL(fileURLWithPath: bundlePath),
            destBundleURL
        ))
        for container in uiContainers {
            if container.storageBookMark != nil {
                continue
            }
            let sourceData = LCPath.dataPath.appendingPathComponent(container.folderName)
            let destData = LCPath.lcGroupDataPath.appendingPathComponent(container.folderName)
            if fm.fileExists(atPath: destData.path) && fm.fileExists(atPath: sourceData.path) {
                let ownedByOther = (sharedModel.apps + sharedModel.hiddenApps).contains { other in
                    if other === self {
                        return false
                    }
                    if other.appInfo.dataUUID == container.folderName {
                        return true
                    }
                    return other.appInfo.containers.contains { $0.folderName == container.folderName }
                }
                if !ownedByOther {
                    try fm.removeItem(at: destData)
                }
            }
            moves.append((sourceData, destData))
        }
        if let tweakFolder = appInfo.tweakFolder, tweakFolder.count > 0 {
            moves.append((
                LCPath.tweakPath.appendingPathComponent(tweakFolder),
                LCPath.lcGroupTweakPath.appendingPathComponent(tweakFolder)
            ))
        }

        try LCUtils.moveFilesAtomicallyAfterPreflight(moves)

        for container in uiContainers {
            if container.storageBookMark != nil {
                continue
            }
            sharedModel.appDataFolderNames.removeAll(where: { $0 == container.folderName })
            container.isShared = true
        }

        if let tweakFolder = appInfo.tweakFolder, tweakFolder.count > 0 {
            sharedModel.tweakFolderNames.removeAll(where: { $0 == tweakFolder })
        }

        appInfo.setBundlePath(destBundleURL.path)
        appInfo.isShared = true
        uiIsShared = true
    }

    enum DeletionChoice {
        case cancel
        case keepData
        case removeData
    }

    var hasCreatedDataFolder: Bool {
        if uiSelectedContainer != nil {
            return true
        }
        let fm = FileManager.default
        for name in ownedDataFolderNames() {
            if fm.fileExists(atPath: LCPath.dataPath.appendingPathComponent(name).path) {
                return true
            }
            if fm.fileExists(atPath: LCPath.lcGroupDataPath.appendingPathComponent(name).path) {
                return true
            }
        }
        return false
    }

    func ownedDataFolderNames() -> [String] {
        var names: [String] = []
        if let uuid = appInfo.dataUUID, !uuid.isEmpty {
            names.append(uuid)
        }
        for container in appInfo.containers {
            if container.storageBookMark != nil || container.folderName.isEmpty {
                continue
            }
            if !names.contains(container.folderName) {
                names.append(container.folderName)
            }
        }
        return names
    }

    func deleteInstalledApp(sharedModel: SharedModel, removeUserData: Bool) throws {
        guard !isBuiltInSideStore else {
            throw "lc.settings.multiLC.cannotConvertBuiltinSideStore".loc
        }
        guard sharedModel.multiLCStatus != 2 else {
            throw "lc.appList.manageInPrimaryTip".loc
        }
        guard !isAppRunning else {
            throw "lc.container.inUse".loc
        }
        if #available(iOS 16.0, *) {
            for name in ownedDataFolderNames() {
                if MultitaskManager.isUsing(container: name) {
                    throw "lc.container.inUse".loc
                }
            }
        }
        for container in appInfo.containers {
            if container.storageBookMark != nil || container.folderName.isEmpty {
                continue
            }
            if let runningLC = LCSharedUtils.getContainerUsingLCScheme(withFolderName: container.folderName) {
                throw String.localizedStringWithFormat("lc.appSettings.appOpenInOtherLc %@ %@".loc, runningLC, runningLC)
            }
        }

        guard let bundlePath = appInfo.bundlePath(), !bundlePath.isEmpty else {
            throw "lc.appList.appInfoInitError".loc
        }
        let bundleURL = URL(fileURLWithPath: bundlePath)
        let fm = FileManager.default
        if fm.fileExists(atPath: bundleURL.path) {
            try fm.removeItem(at: bundleURL)
        }

        var dataError: Error?
        if removeUserData {
            do {
                try removeOwnedDataFolders(sharedModel: sharedModel)
            } catch {
                dataError = error
            }
        }
        clearDeletedAppDefaults()
        removeGuestURLSchemes()

        let applyListRemoval = {
            sharedModel.apps.removeAll { $0 === self }
            sharedModel.hiddenApps.removeAll { $0 === self }
        }
        if Thread.isMainThread {
            applyListRemoval()
        } else {
            DispatchQueue.main.sync(execute: applyListRemoval)
        }
        NSLog("[LC] Delete app removed bundle \\(bundleURL.lastPathComponent) wipeData=\\(removeUserData)")
        if let dataError {
            throw dataError
        }
    }

    private func removeOwnedDataFolders(sharedModel: SharedModel) throws {
        let fm = FileManager.default
        var protected = Set<String>()
        for other in (sharedModel.apps + sharedModel.hiddenApps) where other !== self {
            if let uuid = other.appInfo.dataUUID, !uuid.isEmpty {
                protected.insert(uuid)
            }
            for container in other.appInfo.containers where !container.folderName.isEmpty {
                protected.insert(container.folderName)
            }
        }

        for container in appInfo.containers {
            if container.storageBookMark != nil || container.folderName.isEmpty || protected.contains(container.folderName) {
                continue
            }
            let base = container.isShared ? LCPath.lcGroupDataPath : LCPath.dataPath
            let url = base.appendingPathComponent(container.folderName)
            if fm.fileExists(atPath: url.path) {
                try fm.removeItem(at: url)
            }
            sharedModel.appDataFolderNames.removeAll { $0 == container.folderName }
            LCUtils.removeAppKeychain(dataUUID: container.folderName)
        }

        if let uuid = appInfo.dataUUID, !uuid.isEmpty, !protected.contains(uuid) {
            let primary = (appInfo.isShared || uiIsShared) ? LCPath.lcGroupDataPath : LCPath.dataPath
            let secondary = (appInfo.isShared || uiIsShared) ? LCPath.dataPath : LCPath.lcGroupDataPath
            for base in [primary, secondary] {
                let url = base.appendingPathComponent(uuid)
                if fm.fileExists(atPath: url.path) {
                    try fm.removeItem(at: url)
                }
            }
            sharedModel.appDataFolderNames.removeAll { $0 == uuid }
            LCUtils.removeAppKeychain(dataUUID: uuid)
        }
    }

    private func clearDeletedAppDefaults() {
        let bundleName = appInfo.relativeBundlePath ?? ""
        let bundleId = appInfo.bundleIdentifier() ?? ""
        let folderNames = Set(ownedDataFolderNames())
        var stores = [UserDefaults.standard, LCUtils.appGroupUserDefault]
        if let sharedDefaults = UserDefaults.lcShared() {
            stores.append(sharedDefaults)
        }
        for store in stores {
            let selected = store.string(forKey: "selected") ?? ""
            if (!bundleName.isEmpty && selected == bundleName) || (!bundleId.isEmpty && selected == bundleId) {
                store.removeObject(forKey: "selected")
                store.removeObject(forKey: "launchAppUrlScheme")
            }
            if let container = store.string(forKey: "selectedContainer"), folderNames.contains(container) {
                store.removeObject(forKey: "selectedContainer")
            }
            let launchBundle = store.string(forKey: "LCLaunchExtensionBundleID") ?? ""
            if (!bundleName.isEmpty && launchBundle == bundleName) || (!bundleId.isEmpty && launchBundle == bundleId) {
                store.removeObject(forKey: "LCLaunchExtensionScheme")
                store.removeObject(forKey: "LCLaunchExtensionBundleID")
                store.removeObject(forKey: "LCLaunchExtensionContainerName")
                store.removeObject(forKey: "LCLaunchExtensionLaunchURL")
                store.removeObject(forKey: "LCLaunchExtensionLaunchDate")
            }
        }
    }

    private func removeGuestURLSchemes() {
        guard let schemes = appInfo.urlSchemes() as? [Any], !schemes.isEmpty else {
            return
        }
        UserDefaults.lcShared().mutableArrayValue(forKey: "LCGuestURLSchemes").removeObjects(in: schemes)
    }

    static func copy(fromApp: LCAppModel, toAppInfo: LCAppInfo) {"""

    patch_file(path, [(target, replacement)])


def patch_install_overwrite(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Views/AppList/LCAppListView.swift"
    target = """        var appRelativePath = "\\(newAppInfo.bundleIdentifier()!.sanitizeNonACSII()).app"
        var outputFolder = LCPath.bundlePath.appendingPathComponent(appRelativePath)
        var appToReplace : LCAppModel? = nil
        // Folder exist! show alert for user to choose which bundle to replace
        var sameBundleIdApp = sharedModel.apps.filter { app in
            return app.appInfo.bundleIdentifier()! == newAppInfo.bundleIdentifier()
        }
        if sameBundleIdApp.count == 0 {
            sameBundleIdApp = sharedModel.hiddenApps.filter { app in
                return app.appInfo.bundleIdentifier()! == newAppInfo.bundleIdentifier()
            }
            
            // we found a hidden app, we need to authenticate before proceeding
            if sameBundleIdApp.count > 0 && !sharedModel.isHiddenAppUnlocked {
                do {
                    if !(try await LCUtils.authenticateUser()) {
                        self.installprogressVisible = false
                        return
                    }
                } catch {
                    errorInfo = error.localizedDescription
                    errorShow = true
                    self.installprogressVisible = false
                    return
                }
            }
            
        }
        
        if fm.fileExists(atPath: outputFolder.path) || sameBundleIdApp.count > 0 {
            appRelativePath = "\\(newAppInfo.bundleIdentifier()!)_\\(Int(CFAbsoluteTimeGetCurrent())).app"
            
            self.installOptions = [AppReplaceOption(isReplace: false, nameOfFolderToInstall: appRelativePath)]
            
            for app in sameBundleIdApp {
                self.installOptions.append(AppReplaceOption(isReplace: true, nameOfFolderToInstall: app.appInfo.relativeBundlePath, appToReplace: app))
            }

            guard let installOptionChosen = await installReplaceAlert.open() else {
                // user cancelled
                self.installprogressVisible = false
                try fm.removeItem(at: payloadPath)
                return
            }
            
            if let appToReplace = installOptionChosen.appToReplace, appToReplace.uiIsShared {
                outputFolder = LCPath.lcGroupBundlePath.appendingPathComponent(installOptionChosen.nameOfFolderToInstall)
            } else {
                outputFolder = LCPath.bundlePath.appendingPathComponent(installOptionChosen.nameOfFolderToInstall)
            }
            appRelativePath = installOptionChosen.nameOfFolderToInstall
            appToReplace = installOptionChosen.appToReplace
            if installOptionChosen.isReplace {
                try fm.removeItem(at: outputFolder)
            }
        }"""

    replacement = """        var appRelativePath = "\\(newAppInfo.bundleIdentifier()!.sanitizeNonACSII()).app"
        var outputFolder = LCPath.bundlePath.appendingPathComponent(appRelativePath)
        var appToReplace : LCAppModel? = nil
        var upgradeFinalURL: URL? = nil
        var upgradeStagingURL: URL? = nil
        let newBundleId = newAppInfo.bundleIdentifier() ?? ""

        func bundleIdentifiers(at folder: URL) -> Set<String> {
            var ids = Set<String>()
            if let info = NSDictionary(contentsOf: folder.appendingPathComponent("Info.plist")) as? [String: Any] {
                if let id = info["CFBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(id)
                }
                if let id = info["LCBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(id)
                }
            }
            if let info = NSDictionary(contentsOf: folder.appendingPathComponent("LCAppInfo.plist")) as? [String: Any] {
                if let id = info["LCOrignalBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(id)
                }
            }
            return ids
        }

        let memoryHits = (sharedModel.apps + sharedModel.hiddenApps).filter { app in
            if app.isBuiltInSideStore {
                return false
            }
            let id = app.appInfo.bundleIdentifier() ?? ""
            return !newBundleId.isEmpty && id == newBundleId
        }
        var matchedModel = memoryHits.first(where: { $0.uiIsShared || $0.appInfo.isShared }) ?? memoryHits.first
        var matchedShared = false
        var matchedRelative = appRelativePath
        var matchedFolder: URL? = nil
        if let model = matchedModel {
            matchedShared = model.uiIsShared || model.appInfo.isShared
            matchedRelative = model.appInfo.relativeBundlePath ?? appRelativePath
            let base = matchedShared ? LCPath.lcGroupBundlePath : LCPath.bundlePath
            matchedFolder = base.appendingPathComponent(matchedRelative)
        } else if !newBundleId.isEmpty {
            let roots: [(URL, Bool)] = [(LCPath.lcGroupBundlePath, true), (LCPath.bundlePath, false)]
            scanRoots: for (base, shared) in roots {
                guard let names = try? fm.contentsOfDirectory(atPath: base.path) else {
                    continue
                }
                for name in names where name.hasSuffix(".app") {
                    let folder = base.appendingPathComponent(name)
                    if bundleIdentifiers(at: folder).contains(newBundleId) {
                        matchedShared = shared
                        matchedRelative = name
                        matchedFolder = folder
                        break scanRoots
                    }
                }
            }
        }

        let needsHiddenAuth: Bool = {
            if let model = matchedModel {
                return model.uiIsHidden || model.appInfo.isHidden
            }
            if let folder = matchedFolder,
               let info = NSDictionary(contentsOf: folder.appendingPathComponent("LCAppInfo.plist")) as? [String: Any],
               (info["isHidden"] as? Bool) == true {
                return true
            }
            return false
        }()
        if needsHiddenAuth && !sharedModel.isHiddenAppUnlocked {
            do {
                if !(try await LCUtils.authenticateUser()) {
                    self.installprogressVisible = false
                    try? fm.removeItem(at: payloadPath)
                    return
                }
            } catch {
                errorInfo = error.localizedDescription
                errorShow = true
                self.installprogressVisible = false
                try? fm.removeItem(at: payloadPath)
                return
            }
        }

        if matchedModel != nil || matchedFolder != nil {
            var oldName = matchedModel?.displayName ?? (newAppInfo.displayName() ?? newBundleId)
            var oldVersion = matchedModel?.version ?? "Unknown"
            if matchedModel == nil, let folder = matchedFolder,
               let info = NSDictionary(contentsOf: folder.appendingPathComponent("Info.plist")) as? [String: Any] {
                if let name = info["CFBundleDisplayName"] as? String, !name.isEmpty {
                    oldName = name
                } else if let name = info["CFBundleName"] as? String, !name.isEmpty {
                    oldName = name
                }
                oldVersion = (info["CFBundleShortVersionString"] as? String)
                    ?? (info["CFBundleVersion"] as? String)
                    ?? "Unknown"
            }
            let newVersion = newAppInfo.version() ?? "Unknown"
            let title = String.localizedStringWithFormat("lc.appUpgrade.detectedTitle %@".loc, oldName)
            let message = String.localizedStringWithFormat("lc.appUpgrade.message %@ %@".loc, oldVersion, newVersion)
            let confirmed: Bool = await withUnsafeContinuation { continuation in
                DispatchQueue.main.async {
                    let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
                    let window = scenes.flatMap(\\.windows).first { $0.isKeyWindow } ?? scenes.first?.windows.first
                    var presenter = window?.rootViewController
                    while let presented = presenter?.presentedViewController {
                        presenter = presented
                    }
                    guard let presenter else {
                        continuation.resume(returning: false)
                        return
                    }
                    var resumed = false
                    let finish: (Bool) -> Void = { value in
                        if resumed {
                            return
                        }
                        resumed = true
                        continuation.resume(returning: value)
                    }
                    let alert = UIAlertController(title: title, message: message, preferredStyle: .alert)
                    alert.addAction(UIAlertAction(title: "lc.appUpgrade.overwrite".loc, style: .default) { _ in
                        finish(true)
                    })
                    alert.addAction(UIAlertAction(title: "lc.common.cancel".loc, style: .cancel) { _ in
                        finish(false)
                    })
                    presenter.present(alert, animated: true)
                }
            }
            guard confirmed else {
                self.installprogressVisible = false
                try? fm.removeItem(at: payloadPath)
                return
            }
            if matchedModel == nil, let folder = matchedFolder,
               let existingInfo = LCAppInfo(bundlePath: folder.path) {
                existingInfo.relativeBundlePath = matchedRelative
                existingInfo.isShared = matchedShared
                matchedModel = LCAppModel(appInfo: existingInfo, delegate: self)
            }
            appToReplace = matchedModel
            appRelativePath = matchedRelative
            let finalParent = matchedShared ? LCPath.lcGroupBundlePath : LCPath.bundlePath
            try fm.createDirectory(at: finalParent, withIntermediateDirectories: true)
            upgradeFinalURL = finalParent.appendingPathComponent(matchedRelative)
            let stageRoot = fm.temporaryDirectory.appendingPathComponent("LCUpgrade-\\(UUID().uuidString)", isDirectory: true)
            try fm.createDirectory(at: stageRoot, withIntermediateDirectories: true)
            outputFolder = stageRoot.appendingPathComponent(matchedRelative)
            upgradeStagingURL = outputFolder
        } else if fm.fileExists(atPath: outputFolder.path) {
            appRelativePath = "\\(newBundleId)_\\(Int(CFAbsoluteTimeGetCurrent())).app"
            outputFolder = LCPath.bundlePath.appendingPathComponent(appRelativePath)
        }"""
    patch_file(path, [(target, replacement)])


def patch_app_list_view(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Views/AppList/LCAppListView.swift"
    target = """        DispatchQueue.main.async {
            if let appToReplace {
                let newAppModel = LCAppModel(appInfo: finalNewApp, delegate: self)
                
                if appToReplace.uiIsHidden {
                    sharedModel.hiddenApps.removeAll { $0 == appToReplace }
                    sharedModel.hiddenApps.append(newAppModel)
                } else {
                    sharedModel.apps.removeAll { $0 == appToReplace }
                    sharedModel.apps.append(newAppModel)
                }

            } else {
                let newAppModel = LCAppModel(appInfo: finalNewApp, delegate: self)
                sharedModel.apps.append(newAppModel)
                
                // add url schemes
                if let urlSchemes = finalNewApp.urlSchemes(), urlSchemes.count > 0 {
                    UserDefaults.lcShared().mutableArrayValue(forKey: "LCGuestURLSchemes")
                        .addObjects(from: urlSchemes as! [Any])
                }
            }

            self.installprogressVisible = false
        }"""

    replacement = """        if let finalURL = upgradeFinalURL, let stagingURL = upgradeStagingURL {
            do {
                let backupURL = finalURL.appendingPathExtension("lc-backup")
                if fm.fileExists(atPath: backupURL.path) {
                    try fm.removeItem(at: backupURL)
                }
                if fm.fileExists(atPath: finalURL.path) {
                    try fm.moveItem(at: finalURL, to: backupURL)
                }
                do {
                    try fm.moveItem(at: stagingURL, to: finalURL)
                    try? fm.removeItem(at: backupURL)
                    try? fm.removeItem(at: stagingURL.deletingLastPathComponent())
                } catch {
                    if fm.fileExists(atPath: backupURL.path) && !fm.fileExists(atPath: finalURL.path) {
                        try? fm.moveItem(at: backupURL, to: finalURL)
                    }
                    throw error
                }
                finalNewApp.setBundlePath(finalURL.path)
                finalNewApp.relativeBundlePath = finalURL.lastPathComponent
                finalNewApp.save()
                NSLog("[LC] Overwrite upgrade \\(finalURL.lastPathComponent)")
            } catch {
                try? fm.removeItem(at: stagingURL)
                try? fm.removeItem(at: stagingURL.deletingLastPathComponent())
                self.errorInfo = String.localizedStringWithFormat("lc.appUpgrade.failed %@".loc, error.localizedDescription)
                self.errorShow = true
                self.installprogressVisible = false
                return
            }
        }

        await MainActor.run {
            if let appToReplace {
                let newAppModel = LCAppModel(appInfo: finalNewApp, delegate: self)
                let alreadyShared = appToReplace.uiIsShared || appToReplace.appInfo.isShared || newAppModel.uiIsShared || newAppModel.appInfo.isShared
                if !alreadyShared,
                   sharedModel.multiLCStatus != 2,
                   LCUtils.isAutoConvertToSharedAppEnabled,
                   LCUtils.canUseSharedApps,
                   !newAppModel.isBuiltInSideStore {
                    do {
                        try newAppModel.convertToSharedApp(sharedModel: sharedModel)
                    } catch {
                        NSLog("[LC] Auto-convert to shared app failed for \\(finalNewApp.relativeBundlePath ?? "unknown"), keeping as private app: \\(error.localizedDescription)")
                    }
                }
                
                if appToReplace.uiIsHidden {
                    sharedModel.hiddenApps.removeAll { $0 == appToReplace }
                    sharedModel.hiddenApps.append(newAppModel)
                } else {
                    sharedModel.apps.removeAll { $0 == appToReplace }
                    sharedModel.apps.append(newAppModel)
                }

            } else {
                let newAppModel = LCAppModel(appInfo: finalNewApp, delegate: self)
                if sharedModel.multiLCStatus != 2,
                   LCUtils.isAutoConvertToSharedAppEnabled,
                   LCUtils.canUseSharedApps,
                   !newAppModel.isBuiltInSideStore,
                   !newAppModel.uiIsShared {
                    do {
                        try newAppModel.convertToSharedApp(sharedModel: sharedModel)
                    } catch {
                        NSLog("[LC] Auto-convert to shared app failed for \\(finalNewApp.relativeBundlePath ?? "unknown"), keeping as private app: \\(error.localizedDescription)")
                    }
                }
                sharedModel.apps.append(newAppModel)
                
                // add url schemes
                if let urlSchemes = finalNewApp.urlSchemes(), urlSchemes.count > 0 {
                    UserDefaults.lcShared().mutableArrayValue(forKey: "LCGuestURLSchemes")
                        .addObjects(from: urlSchemes as! [Any])
                }
            }

            self.installprogressVisible = false
        }"""

    patch_file(path, [(target, replacement)])


def patch_app_settings_view(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Views/AppList/AppSettings/LCAppSettingsView.swift"
    target = """        do {
            try LCPath.ensureAppGroupPaths()

            var moves: [(URL, URL)] = [];
            moves.append((
                URL(fileURLWithPath: appInfo.bundlePath()),
                LCPath.lcGroupBundlePath.appendingPathComponent(appInfo.relativeBundlePath)
            ))
            for container in model.uiContainers {
                if container.storageBookMark != nil {
                    continue
                }
                
                moves.append((
                    LCPath.dataPath.appendingPathComponent(container.folderName),
                    LCPath.lcGroupDataPath.appendingPathComponent(container.folderName)
                ))
            }
            if let tweakFolder = appInfo.tweakFolder, tweakFolder.count > 0 {
                moves.append((
                    LCPath.tweakPath.appendingPathComponent(tweakFolder),
                    LCPath.lcGroupTweakPath.appendingPathComponent(tweakFolder)
                ))
            }
            
            try LCUtils.moveFilesAtomicallyAfterPreflight(moves)
            
            for container in model.uiContainers {
                if container.storageBookMark != nil {
                    continue
                }
                sharedModel.appDataFolderNames.removeAll(where: { s in
                    return s == container.folderName
                })
                container.isShared = true
            }
            
            if let tweakFolder = appInfo.tweakFolder, tweakFolder.count > 0 {
                sharedModel.tweakFolderNames.removeAll(where: { s in
                    return s == tweakFolder
                })
            }
            
            appInfo.setBundlePath(LCPath.lcGroupBundlePath.appendingPathComponent(appInfo.relativeBundlePath).path)
            appInfo.isShared = true
            model.uiIsShared = true
        } catch {
            errorInfo = error.localizedDescription
            errorShow = true
        }"""

    replacement = """        do {
            try await MainActor.run {
                try model.convertToSharedApp(sharedModel: sharedModel)
            }
        } catch {
            errorInfo = error.localizedDescription
            errorShow = true
        }"""

    target_delete_section = """            } header: {
                Text("lc.common.statistics")
            }

        }
        .navigationTitle(appInfo.displayName())"""
    replacement_delete_section = """            } header: {
                Text("lc.common.statistics")
            }

            if sharedModel.multiLCStatus != 2 && !model.isBuiltInSideStore {
                Section {
                    Button(role: .destructive) {
                        Task { await confirmAndDeleteCurrentApp() }
                    } label: {
                        Label("lc.appDelete.deleteApp".loc, systemImage: "trash")
                    }
                    .disabled(model.isAppRunning)
                }
            }

        }
        .navigationTitle(appInfo.displayName())"""

    target_delete_func = """    func createFolder() async {"""
    replacement_delete_func = """    func confirmAndDeleteCurrentApp() async {
        guard sharedModel.multiLCStatus != 2 else {
            errorInfo = "lc.appList.manageInPrimaryTip".loc
            errorShow = true
            return
        }
        guard let presenter = LCAppDeletionPresenter.topViewController() else {
            errorInfo = String.localizedStringWithFormat("lc.appDelete.failed %@".loc, "lc.appList.appInfoInitError".loc)
            errorShow = true
            return
        }
        let choice = await presenter.presentAppDeletionChoice(app: model)
        let removeUserData: Bool
        switch choice {
        case .cancel:
            return
        case .keepData:
            removeUserData = false
        case .removeData:
            removeUserData = true
        }
        do {
            try model.deleteInstalledApp(sharedModel: sharedModel, removeUserData: removeUserData)
            model.delegate?.closeNavigationView()
        } catch {
            let message = String.localizedStringWithFormat("lc.appDelete.failed %@".loc, error.localizedDescription)
            NSLog("[LC] Delete app failed: \\(message)")
            errorInfo = message
            errorShow = true
        }
    }

    func createFolder() async {"""

    patch_file(
        path,
        [
            (target, replacement),
            (target_delete_section, replacement_delete_section),
            (target_delete_func, replacement_delete_func),
        ],
    )


def patch_app_banner(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Views/AppList/LCAppBanner/LCAppBannerViewController.swift"
    target_menu = """        if !model.uiIsShared {
            sectionChildren.append(UIAction(
                title: "lc.appBanner.uninstall".loc,
                image: UIImage(systemName: "trash"),
                attributes: .destructive
            ) { [weak self] _ in
                Task { [weak self] in
                    await self?.uninstall()
                }
            })
        }

        menuChildren.append(UIMenu(
            title: appInfo.relativeBundlePath ?? "",
            options: .displayInline,
            children: sectionChildren
        ))
        return UIMenu(title: "", children: menuChildren)
    }"""
    replacement_menu = """        menuChildren.append(UIMenu(
            title: appInfo.relativeBundlePath ?? "",
            options: .displayInline,
            children: sectionChildren
        ))
        if DataManager.shared.model.multiLCStatus != 2 && !model.isBuiltInSideStore {
            let deleteAction = UIAction(
                title: "lc.appDelete.deleteApp".loc,
                image: UIImage(systemName: "trash"),
                attributes: .destructive
            ) { [weak self] _ in
                Task { [weak self] in
                    await self?.uninstall()
                }
            }
            menuChildren.append(UIMenu(title: "", options: .displayInline, children: [deleteAction]))
        }
        return UIMenu(title: "", children: menuChildren)
    }"""

    target_uninstall = """    private func uninstall() async {
        let appInfo = configuration.model.appInfo
        let displayName = appInfo.displayName() ?? configuration.model.displayName
        let shouldUninstall = await presentConfirmation(
            title: "lc.appBanner.confirmUninstallTitle".loc,
            message: "lc.appBanner.confirmUninstallMsg %@".localizeWithFormat(displayName),
            confirmTitle: "lc.appBanner.uninstall".loc,
            cancelTitle: "lc.common.cancel".loc
        )
        guard shouldUninstall == true else {
            return
        }

        var shouldRemoveAppFolders = false
        let containers = appInfo.containers
        if !containers.isEmpty {
            shouldRemoveAppFolders = await presentConfirmation(
                title: "lc.appBanner.deleteDataTitle".loc,
                message: "lc.appBanner.deleteDataMsg %@".localizeWithFormat(displayName),
                confirmTitle: "lc.common.delete".loc,
                cancelTitle: "lc.common.no".loc
            ) == true
        }

        do {
            guard let bundlePath = appInfo.bundlePath() else {
                throw CocoaError(.fileNoSuchFile)
            }

            let fileManager = FileManager.default
            try fileManager.removeItem(atPath: bundlePath)
            delegate.removeApp(app: configuration.model)

            if shouldRemoveAppFolders {
                for container in containers {
                    let dataUUID = container.folderName
                    try fileManager.removeItem(at: LCPath.dataPath.appendingPathComponent(dataUUID))
                    LCUtils.removeAppKeychain(dataUUID: dataUUID)
                    DataManager.shared.model.appDataFolderNames.removeAll { $0 == dataUUID }
                }
            }
        } catch {
            showError(error.localizedDescription)
        }
    }"""
    replacement_uninstall = """    private func uninstall() async {
        guard DataManager.shared.model.multiLCStatus != 2 else {
            showError("lc.appList.manageInPrimaryTip".loc)
            return
        }
        let choice = await presentAppDeletionChoice(app: configuration.model)
        let removeUserData: Bool
        switch choice {
        case .cancel:
            return
        case .keepData:
            removeUserData = false
        case .removeData:
            removeUserData = true
        }
        do {
            try configuration.model.deleteInstalledApp(
                sharedModel: DataManager.shared.model,
                removeUserData: removeUserData
            )
        } catch {
            let message = String.localizedStringWithFormat("lc.appDelete.failed %@".loc, error.localizedDescription)
            NSLog("[LC] Delete app failed: \\(message)")
            showError(message)
        }
    }"""
    patch_file(path, [(target_menu, replacement_menu), (target_uninstall, replacement_uninstall)])


def patch_view_extensions(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Utilities/ViewExtensions.swift"
    target = """        if let presentedViewController {
            presentedViewController.dismiss(animated: true, completion: presentError)
        } else {
            presentError()
        }
    }
}"""
    replacement = """        if let presentedViewController {
            presentedViewController.dismiss(animated: true, completion: presentError)
        } else {
            presentError()
        }
    }

    func presentAppDeletionChoice(app: LCAppModel) async -> LCAppModel.DeletionChoice {
        let displayName = app.displayName
        let hasData = app.hasCreatedDataFolder
        let title = String.localizedStringWithFormat("lc.appDelete.confirmTitle %@".loc, displayName)
        let message: String
        if app.uiIsShared || app.appInfo.isShared {
            message = hasData ? "lc.appDelete.sharedHasData".loc : "lc.appDelete.sharedNoData".loc
        } else {
            message = hasData ? "lc.appDelete.privateHasData".loc : "lc.appDelete.privateNoData".loc
        }

        guard viewIfLoaded?.window != nil else {
            if let top = LCAppDeletionPresenter.topViewController(), top !== self {
                return await top.presentAppDeletionChoice(app: app)
            }
            return .cancel
        }

        return await withUnsafeContinuation { continuation in
            var resumed = false
            let finish: (LCAppModel.DeletionChoice) -> Void = { choice in
                if resumed {
                    return
                }
                resumed = true
                continuation.resume(returning: choice)
            }
            let alert = UIAlertController(title: title, message: message, preferredStyle: .alert)
            if hasData {
                alert.addAction(UIAlertAction(title: "lc.appDelete.keepData".loc, style: .destructive) { _ in
                    finish(.keepData)
                })
                alert.addAction(UIAlertAction(title: "lc.appDelete.wipeData".loc, style: .destructive) { _ in
                    finish(.removeData)
                })
            } else {
                alert.addAction(UIAlertAction(title: "lc.appDelete.deleteApp".loc, style: .destructive) { _ in
                    finish(.keepData)
                })
            }
            alert.addAction(UIAlertAction(title: "lc.common.cancel".loc, style: .cancel) { _ in
                finish(.cancel)
            })
            self.present(alert, animated: true)
        }
    }
}

enum LCAppDeletionPresenter {
    static func topViewController() -> UIViewController? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let window = scenes.flatMap(\\.windows).first { $0.isKeyWindow } ?? scenes.first?.windows.first
        var top = window?.rootViewController
        while let presented = top?.presentedViewController {
            top = presented
        }
        return top
    }
}"""
    patch_file(path, [(target, replacement)])


def patch_settings_view(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift"
    target_storage = """    @AppStorage("LCDontSignApp", store: LCUtils.appGroupUserDefault) var dontSignApp = false"""
    replacement_storage = """    @AppStorage("LCDontSignApp", store: LCUtils.appGroupUserDefault) var dontSignApp = false
    @AppStorage(LCUtils.autoConvertToSharedAppKey, store: LCUtils.appGroupUserDefault) var autoConvertToSharedApp = true"""

    target_section = """                    } footer: {
                        Text("lc.settings.multiLCDesc".loc)
                    }
                }"""

    replacement_section = """                    } footer: {
                        Text("lc.settings.multiLCDesc".loc)
                    }
                }
                if sharedModel.multiLCStatus != 2 && LCUtils.canUseSharedApps {
                    Section {
                        Toggle(isOn: $autoConvertToSharedApp) {
                            Text("lc.settings.autoConvertToSharedApp".loc)
                        }
                    } footer: {
                        Text("lc.settings.autoConvertToSharedAppDesc".loc)
                    }
                }"""

    patch_file(
        path,
        [
            (target_storage, replacement_storage),
            (target_section, replacement_section),
        ],
    )


def patch_multi_lc_view(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Views/Settings/LCMultiLCManagementView.swift"

    target_props = """struct LCMultiLCManagementView : View, InstallAnotherLCButtonDelegate {
    @AppStorage("LCMultiAllowGameCategory") var useGameCategory = false
    @AppStorage("LCMultiAllowGameMode") var allowGameMode = false
    @State var errorShow = false
    @State var errorInfo = ""
    @State var successShow = false
    @State var successInfo = ""
    
    @State private var showShareSheet = false
    @State private var shareURL : URL? = nil
    @StateObject private var installLC2Alert = AlertHelper<Int>()
    @State private var launchPriorityItems: [LaunchPriorityLC] = []"""

    replacement_props = """struct LCMultiLCManagementView : View, InstallAnotherLCButtonDelegate {
    @AppStorage("LCMultiAllowGameCategory") var useGameCategory = false
    @AppStorage("LCMultiAllowGameMode") var allowGameMode = false
    @AppStorage(LCUtils.autoConvertToSharedAppKey, store: LCUtils.appGroupUserDefault) var autoConvertToSharedApp = true
    @State var errorShow = false
    @State var errorInfo = ""
    @State var successShow = false
    @State var successInfo = ""
    
    @State private var showShareSheet = false
    @State private var shareURL : URL? = nil
    @StateObject private var installLC2Alert = AlertHelper<Int>()
    @StateObject private var convertAllToSharedAlert = YesNoHelper()
    @State private var convertAllCandidateCount = 0
    @State private var isConvertingAllToShared = false
    @State private var launchPriorityItems: [LaunchPriorityLC] = []
    @EnvironmentObject private var sharedModel : SharedModel"""

    target_form_section = """            Section {
                InstallAnotherLCButton(lcName: "LiveContainer2", delegate: self)
                InstallAnotherLCButton(lcName: "LiveContainer3", delegate: self)
            } header: {
                Text("lc.settings.multiLCInstall".loc)
            }"""

    replacement_form_section = """            Section {
                InstallAnotherLCButton(lcName: "LiveContainer2", delegate: self)
                InstallAnotherLCButton(lcName: "LiveContainer3", delegate: self)
            } header: {
                Text("lc.settings.multiLCInstall".loc)
            }

            Section {
                Toggle(isOn: $autoConvertToSharedApp) {
                    Text("lc.settings.autoConvertToSharedApp".loc)
                }
                Button {
                    Task { await convertAllPrivateAppsToShared() }
                } label: {
                    HStack {
                        Text("lc.settings.multiLC.convertAllPrivateToShared".loc)
                        Spacer()
                        if isConvertingAllToShared {
                            ProgressView()
                        }
                    }
                }
                .disabled(isConvertingAllToShared || sharedModel.multiLCStatus == 2)
            } header: {
                Text("lc.settings.multiLC.sharedApps".loc)
            } footer: {
                Text("lc.settings.autoConvertToSharedAppDesc".loc)
            }"""

    target_alerts = """        .navigationTitle("lc.settings.multiLC".loc)
        .navigationBarTitleDisplayMode(.inline)
    }"""

    replacement_alerts = """        .alert("lc.settings.multiLC.convertAllPrivateToShared".loc, isPresented: $convertAllToSharedAlert.show) {
            Button {
                convertAllToSharedAlert.close(result: true)
            } label: {
                Text("lc.common.move".loc)
            }
            Button("lc.common.cancel".loc, role: .cancel) {
                convertAllToSharedAlert.close(result: false)
            }
        } message: {
            Text(String.localizedStringWithFormat("lc.settings.multiLC.convertAllPrivateConfirm %lld".loc, Int64(convertAllCandidateCount)))
        }
        .alert("lc.common.error".loc, isPresented: $errorShow) {
            Button("lc.common.ok".loc, role: .cancel) {}
        } message: {
            Text(errorInfo)
        }
        .alert("lc.common.success".loc, isPresented: $successShow) {
            Button("lc.common.ok".loc, role: .cancel) {}
        } message: {
            Text(successInfo)
        }
        .navigationTitle("lc.settings.multiLC".loc)
        .navigationBarTitleDisplayMode(.inline)
    }"""

    target_end = """        } catch {
            errorInfo = error.localizedDescription
            errorShow = true
        }
    }
}"""

    replacement_end = """        } catch {
            errorInfo = error.localizedDescription
            errorShow = true
        }
    }

    private func privateAppCandidates() -> [LCAppModel] {
        var allApps = sharedModel.apps
        if sharedModel.isHiddenAppUnlocked {
            allApps.append(contentsOf: sharedModel.hiddenApps)
        }
        return allApps.filter { !$0.uiIsShared && !$0.appInfo.isShared && !$0.isBuiltInSideStore }
    }

    func convertAllPrivateAppsToShared() async {
        guard !isConvertingAllToShared else {
            return
        }
        guard sharedModel.multiLCStatus != 2 else {
            errorInfo = "lc.appList.manageInPrimaryTip".loc
            errorShow = true
            return
        }
        guard LCUtils.canUseSharedApps else {
            errorInfo = "lc.settings.multiLC.sharedAppUnavailable".loc
            errorShow = true
            return
        }

        let initialCandidates = privateAppCandidates()
        guard !initialCandidates.isEmpty else {
            successInfo = "lc.settings.multiLC.convertAllPrivateResultNone".loc
            successShow = true
            return
        }

        convertAllCandidateCount = initialCandidates.count
        guard let confirmed = await convertAllToSharedAlert.open(), confirmed else {
            return
        }

        isConvertingAllToShared = true
        defer {
            isConvertingAllToShared = false
        }

        let candidates = privateAppCandidates()
        var convertedCount = 0
        var skippedCount = 0
        var skippedReasons: [String] = []

        for app in candidates {
            do {
                try await MainActor.run {
                    try app.convertToSharedApp(sharedModel: sharedModel)
                }
                convertedCount += 1
            } catch {
                skippedCount += 1
                skippedReasons.append("\\(app.displayName): \\(error.localizedDescription)")
                NSLog("[LC] Batch convert to shared failed for \\(app.appInfo.relativeBundlePath ?? app.displayName): \\(error.localizedDescription)")
            }
        }

        var message = String.localizedStringWithFormat(
            "lc.settings.multiLC.convertAllPrivateResult %lld %lld".loc,
            Int64(convertedCount),
            Int64(skippedCount)
        )
        if !skippedReasons.isEmpty {
            let preview = skippedReasons.prefix(3).joined(separator: "\\n")
            message += "\\n\\n\\(preview)"
        }
        successInfo = message
        successShow = true
    }
}"""

    patch_file(
        path,
        [
            (target_props, replacement_props),
            (target_form_section, replacement_form_section),
            (target_alerts, replacement_alerts),
            (target_end, replacement_end),
        ],
    )


def patch_xcstrings(lc_root: Path) -> None:
    path = lc_root / "Resources/Localizable.xcstrings"
    data = json.loads(path.read_text(encoding="utf-8"))
    strings = data["strings"]

    # 1. Fill upstream keys missing zh-Hans
    existing_zh_additions = {
        "lc.appSettings.classicModeDesc": "（实验性）引导系统以合适分辨率显示应用。在 iPadOS 上，如果应用不原生支持 iPad，将以 iPhone 模式显示。",
        "lc.appSettings.selected32BitEmulator": "32 位模拟器",
        "lc.settings.selected32BitEmulator": "默认 32 位模拟器",
    }
    for key, zh_val in existing_zh_additions.items():
        entry = strings.setdefault(key, {"extractionState": "manual", "localizations": {}})
        locs = entry.setdefault("localizations", {})
        if "zh-Hans" not in locs:
            locs["zh-Hans"] = {"stringUnit": {"state": "translated", "value": zh_val}}

    # 2. Add new auto-share & batch-share keys (en + zh-Hans)
    new_entries = {
        "lc.settings.autoConvertToSharedApp": (
            "Auto-Convert New Apps to Shared",
            "新装 App 默认转为共享 App",
        ),
        "lc.settings.autoConvertToSharedAppDesc": (
            "Automatically convert newly installed IPAs to Shared Apps so they can be used directly across multiple LiveContainers and multitasking.",
            "安装新 IPA 后自动转为共享 App，免手动逐个切换，供多 LiveContainer 与多任务直接使用",
        ),
        "lc.settings.multiLC.sharedApps": (
            "Shared Apps",
            "共享 App",
        ),
        "lc.settings.multiLC.convertAllPrivateToShared": (
            "Convert All Private Apps to Shared",
            "将现有私有 App 全部转为共享 App",
        ),
        "lc.settings.multiLC.convertAllPrivateConfirm %lld": (
            "Convert %lld private app(s) to Shared Apps for multiple LiveContainers and multitasking? Running apps will be skipped automatically.",
            "即将把现有的 %lld 个私有 App 全部转为共享 App，供多 LiveContainer 与多任务直接使用。运行中的 App 将自动跳过。",
        ),
        "lc.settings.multiLC.convertAllPrivateResult %lld %lld": (
            "Converted %lld app(s) to Shared App, skipped %lld.",
            "已转换 %lld 个为共享 App，跳过 %lld 个。",
        ),
        "lc.settings.multiLC.convertAllPrivateResultNone": (
            "No private apps need to be converted. All apps are already Shared Apps.",
            "当前没有需要转换的私有 App，所有 App 均已为共享 App。",
        ),
        "lc.settings.multiLC.sharedAppUnavailable": (
            "App Group is unavailable. Please install LiveContainer via SideStore, AltStore, or a certificate with App Group enabled.",
            "当前 App Group 不可用，请确认已通过 SideStore、AltStore 或开启 App Group 的证书安装 LiveContainer。",
        ),
        "lc.settings.multiLC.cannotConvertBuiltinSideStore": (
            "Built-in SideStore cannot be converted to a Shared App.",
            "内置 SideStore 不可转换为共享 App。",
        ),
        "lc.appDelete.deleteApp": (
            "Delete App",
            "删除 App",
        ),
        "lc.appDelete.confirmTitle %@": (
            "Delete \"%@\"?",
            "删除「%@」？",
        ),
        "lc.appDelete.sharedHasData": (
            "This is a Shared App. Deleting it removes the app from both the primary LiveContainer and LiveContainer2. Choose whether to keep user data.",
            "这是共享 App，删除后主 LiveContainer 与 LiveContainer2 都将移除此应用。请选择是否保留用户数据。",
        ),
        "lc.appDelete.privateHasData": (
            "Choose whether to delete only the app, or permanently delete the app together with its user data.",
            "请选择仅删除应用本体，或连同用户数据一起彻底删除。",
        ),
        "lc.appDelete.sharedNoData": (
            "This is a Shared App. Deleting it removes the app from both the primary LiveContainer and LiveContainer2.",
            "这是共享 App，删除后主 LiveContainer 与 LiveContainer2 都将移除此应用。",
        ),
        "lc.appDelete.privateNoData": (
            "This will delete the app.",
            "将删除此应用。",
        ),
        "lc.appDelete.keepData": (
            "Delete App (Keep Data)",
            "删除 App（保留数据）",
        ),
        "lc.appDelete.wipeData": (
            "Delete Completely (Including User Data)",
            "彻底删除（含用户数据）",
        ),
        "lc.appDelete.failed %@": (
            "Delete failed: %@",
            "删除失败：%@",
        ),
        "lc.appUpgrade.detectedTitle %@": (
            "Installed app \"%@\" was found",
            "检测到已安装的「%@」",
        ),
        "lc.appUpgrade.message %@ %@": (
            "Current version %@, new package version %@. Overwrite upgrade now? User data and the shared state will be kept.",
            "当前版本 %@，新安装包版本 %@。是否直接覆盖升级？（将保留原有用户数据与共享状态）",
        ),
        "lc.appUpgrade.overwrite": (
            "Overwrite Upgrade",
            "覆盖升级",
        ),
        "lc.appUpgrade.failed %@": (
            "Overwrite upgrade failed: %@",
            "覆盖升级失败：%@",
        ),
        "lc.appUpgrade.destExists": (
            "Another app already occupies this install location in the shared folder, so the overwrite upgrade cannot continue.",
            "共享目录里已有其他 App 占用该安装位置，无法覆盖升级。",
        ),
    }

    for key, (en_val, zh_val) in new_entries.items():
        strings[key] = {
            "extractionState": "manual",
            "localizations": {
                "en": {"stringUnit": {"state": "translated", "value": en_val}},
                "zh-Hans": {"stringUnit": {"state": "translated", "value": zh_val}},
            },
        }

    missing_zh = [
        k for k, v in strings.items()
        if "en" in v.get("localizations", {}) and "zh-Hans" not in v.get("localizations", {})
    ]
    if missing_zh:
        raise RuntimeError(f"Localizable.xcstrings still missing zh-Hans for keys: {missing_zh}")

    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    print(f"Patched: {path} (total keys={len(strings)}, missing zh-Hans=0)")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <LiveContainer-repo-dir>", file=sys.stderr)
        return 2

    lc_root = Path(sys.argv[1]).resolve()
    if not (lc_root / "LiveContainer.xcodeproj").is_dir():
        print(f"ERROR: Not a LiveContainer repo: {lc_root}", file=sys.stderr)
        return 1

    patch_utils_extensions(lc_root)
    patch_app_model(lc_root)
    patch_install_overwrite(lc_root)
    patch_app_list_view(lc_root)
    patch_app_settings_view(lc_root)
    patch_app_banner(lc_root)
    patch_view_extensions(lc_root)
    patch_settings_view(lc_root)
    patch_multi_lc_view(lc_root)
    patch_xcstrings(lc_root)
    print("OK: All LiveContainer source & localization patches applied cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
