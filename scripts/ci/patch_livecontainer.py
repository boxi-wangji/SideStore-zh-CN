#!/usr/bin/env python3
"""Patch LiveContainer source tree with:
1. Auto-Convert New Apps to Shared App (default ON, persisted in LCUtils.appGroupUserDefault)
2. One-click "Convert All Private Apps to Shared" action in Settings -> Multiple LiveContainers
3. Shared atomic conversion helper LCAppModel.convertToSharedApp(sharedModel:) protecting built-in SideStore
4. Delete private and shared apps from the primary LiveContainer long-press menu and Settings
5. Overwrite-upgrade an already installed bundle id while keeping user data and shared state
6. Sources tab default-expanded sections with per-URL persisted expansion state across refreshes, tab switches, and restarts
7. Smart 3-state version + build comparison (Install / Update / Installed) scanning both private Applications and shared Shared/Applications, with 1-click seamless in-place update from Sources
8. 100% Simplified Chinese (zh-Hans) localization coverage in Resources/Localizable.xcstrings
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
    }

    public static let hostSelfUpdateInstallURLString = "sidestore://install?url=http%3A%2F%2F10.0.0.130%3A18766%2Fhost%2Flivecontainer-sidestore.ipa"

    @MainActor
    static func triggerHostSelfUpdate(delegate: LCAppModelDelegate? = nil) {
        if UserDefaults.sideStoreExist() {
            let model = DataManager.shared.model
            let resolvedDelegate = delegate
                ?? model.apps.first(where: { $0.delegate != nil })?.delegate
                ?? model.hiddenApps.first(where: { $0.delegate != nil })?.delegate
            LCUtils.openSideStore(delegate: resolvedDelegate, urlStr: hostSelfUpdateInstallURLString)
        } else if let url = URL(string: hostSelfUpdateInstallURLString) {
            UIApplication.shared.open(url)
        }
    }"""

    patch_file(path, [(target, replacement)])


def patch_app_info(lc_root: Path) -> None:
    header_path = lc_root / "LiveContainerSwiftUI/Models/LCAppInfo.h"
    target_h = """- (NSString*)bundleIdentifier;
- (NSString*)version;"""
    replacement_h = """- (NSString*)bundleIdentifier;
- (NSString*)version;
- (NSString*)buildVersion;
- (BOOL)reloadBundleMetadata NS_SWIFT_NAME(reloadBundleMetadata());"""
    patch_file(header_path, [(target_h, replacement_h)])

    impl_path = lc_root / "LiveContainerSwiftUI/Models/LCAppInfo.m"
    target_m = """- (NSString*)version {
    NSString* version = _infoPlist[@"CFBundleShortVersionString"];
    if (!version) {
        version = _infoPlist[@"CFBundleVersion"];
    }
    if(version) {
        return version;
    } else {
        return @"Unknown";
    }
}"""
    replacement_m = """- (NSString*)version {
    id shortRaw = _infoPlist[@"CFBundleShortVersionString"];
    NSString* version = nil;
    if ([shortRaw isKindOfClass:NSString.class] && [(NSString*)shortRaw length] > 0) {
        version = (NSString*)shortRaw;
    } else if ([shortRaw isKindOfClass:NSNumber.class]) {
        version = [(NSNumber*)shortRaw stringValue];
    }
    if (!version || [version length] == 0) {
        version = [self buildVersion];
    }
    if(version && [version length] > 0) {
        return version;
    } else {
        return @"Unknown";
    }
}

- (NSString*)buildVersion {
    id raw = _infoPlist[@"CFBundleVersion"];
    if ([raw isKindOfClass:NSString.class] && [(NSString*)raw length] > 0) {
        return (NSString*)raw;
    }
    if ([raw isKindOfClass:NSNumber.class]) {
        return [(NSNumber*)raw stringValue];
    }
    return nil;
}

- (BOOL)reloadBundleMetadata {
    if (!_bundlePath || [_bundlePath length] == 0) {
        return NO;
    }
    NSString* plistPath = [_bundlePath stringByAppendingPathComponent:@"Info.plist"];
    NSMutableDictionary* latest = [NSMutableDictionary dictionaryWithContentsOfFile:plistPath];
    if (!latest) {
        return NO;
    }
    NSString* oldShort = [_infoPlist[@"CFBundleShortVersionString"] description] ?: @"";
    NSString* oldBuild = [_infoPlist[@"CFBundleVersion"] description] ?: @"";
    NSString* oldDisplay = [_infoPlist[@"CFBundleDisplayName"] description] ?: @"";
    NSString* newShort = [latest[@"CFBundleShortVersionString"] description] ?: @"";
    NSString* newBuild = [latest[@"CFBundleVersion"] description] ?: @"";
    NSString* newDisplay = [latest[@"CFBundleDisplayName"] description] ?: @"";
    BOOL changed = ![oldShort isEqualToString:newShort]
        || ![oldBuild isEqualToString:newBuild]
        || ![oldDisplay isEqualToString:newDisplay];
    _infoPlist = latest;
    NSMutableDictionary* latestLC = [NSMutableDictionary dictionaryWithContentsOfFile:[_bundlePath stringByAppendingPathComponent:@"LCAppInfo.plist"]];
    if (latestLC) {
        _info = latestLC;
    }
    return changed;
}"""
    patch_file(impl_path, [(target_m, replacement_m)])


def patch_app_model(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Models/LCAppModel.swift"
    target_version = """    public var version: String {
        get {
            return appInfo.version() ?? "?"
        }
    }"""
    replacement_version = """    public var version: String {
        get {
            return appInfo.version() ?? "?"
        }
    }

    public var buildVersion: String? {
        if let raw = appInfo.buildVersion()?.trimmingCharacters(in: .whitespacesAndNewlines), !raw.isEmpty {
            return raw
        }
        return nil
    }

    public var formattedVersion: String {
        LCSourceVersionComparator.formatVersion(
            shortVersion: appInfo.version(),
            buildVersion: buildVersion
        )
    }"""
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

    target_run_sign = """        try await signApp(force: false)"""
    replacement_run_sign = """        if !isBuiltInSideStore {
            _ = LCSideStoreCertAutoSync.syncIfNeeded()
        }
        try await signApp(force: false)"""

    patch_file(path, [(target_version, replacement_version), (target, replacement), (target_run_sign, replacement_run_sign)])


def patch_shared_model(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Utilities/Shared.swift"
    target = """    @Published var isJITModalOpen = false"""
    replacement = """    @Published var isJITModalOpen = false
    @Published var isInstallingApp = false"""
    patch_file(path, [(target, replacement)])


def write_source_state_core(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Utilities/LCSourceStateCore.swift"
    content = '''//
//  LCSourceStateCore.swift
//  LiveContainerSwiftUI
//

import Foundation

public enum LCSourceInstallState: Equatable {
    case notInstalled
    case updateAvailable(installedVersion: String, installedBuild: String?)
    case installed(installedVersion: String, installedBuild: String?)

    public var isInstalled: Bool {
        switch self {
        case .notInstalled:
            return false
        case .updateAvailable, .installed:
            return true
        }
    }
}

public struct LCInstalledAppRecord: Equatable, Hashable {
    public let bundleIdentifier: String
    public let shortVersion: String
    public let buildVersion: String?
    public let isShared: Bool

    public init(bundleIdentifier: String, shortVersion: String, buildVersion: String?, isShared: Bool) {
        self.bundleIdentifier = LCSourceVersionComparator.normalizeBundleIdentifier(bundleIdentifier)
        self.shortVersion = shortVersion.trimmingCharacters(in: .whitespacesAndNewlines)
        let trimmedBuild = buildVersion?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        self.buildVersion = trimmedBuild.isEmpty ? nil : trimmedBuild
        self.isShared = isShared
    }

    public var formattedVersion: String {
        LCSourceVersionComparator.formatVersion(shortVersion: shortVersion, buildVersion: buildVersion)
    }
}

public enum LCSourceVersionComparator {
    public static func normalizeBundleIdentifier(_ raw: String?) -> String {
        (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }

    public static func formatVersion(shortVersion: String?, buildVersion: String?) -> String {
        let shortTrimmed = (shortVersion ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let buildTrimmed = (buildVersion ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let validShort = (shortTrimmed.isEmpty || shortTrimmed == "?" || shortTrimmed.caseInsensitiveCompare("unknown") == .orderedSame) ? "" : shortTrimmed
        let validBuild = (buildTrimmed.isEmpty || buildTrimmed == "?" || buildTrimmed.caseInsensitiveCompare("unknown") == .orderedSame) ? "" : buildTrimmed
        if validShort.isEmpty && validBuild.isEmpty {
            return "?"
        }
        if validShort.isEmpty {
            return validBuild
        }
        if validBuild.isEmpty {
            return validShort
        }
        if stripLeadingV(validShort).caseInsensitiveCompare(stripLeadingV(validBuild)) == .orderedSame {
            return validShort
        }
        return "\\(validShort) (\\(validBuild))"
    }

    private static func plistString(_ raw: Any?) -> String {
        if let str = raw as? String {
            return str.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        if let num = raw as? NSNumber {
            return num.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return ""
    }

    private static func stripLeadingV(_ raw: String) -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.count > 1 && (trimmed.hasPrefix("v") || trimmed.hasPrefix("V")) {
            let second = trimmed[trimmed.index(after: trimmed.startIndex)]
            if second.isNumber {
                return String(trimmed.dropFirst())
            }
        }
        return trimmed
    }

    private static func splitVersionCoreAndPrerelease(_ raw: String) -> (core: [String], prerelease: [String]?) {
        let cleaned = stripLeadingV(raw)
        let withoutBuildMeta = cleaned.split(separator: "+", maxSplits: 1, omittingEmptySubsequences: false).first.map(String.init) ?? cleaned
        let parts = withoutBuildMeta.split(separator: "-", maxSplits: 1, omittingEmptySubsequences: false)
        let coreStr = parts.first.map(String.init) ?? ""
        let coreSegments = coreStr.isEmpty ? ["0"] : coreStr.split(separator: ".", omittingEmptySubsequences: false).map { $0.isEmpty ? "0" : String($0) }
        if parts.count > 1 {
            let preStr = String(parts[1])
            let preSegments = preStr.split(separator: ".", omittingEmptySubsequences: false).map(String.init)
            return (coreSegments, preSegments)
        }
        return (coreSegments, nil)
    }

    private static func compareSegment(_ lhs: String, _ rhs: String) -> ComparisonResult {
        if let lNum = UInt64(lhs), let rNum = UInt64(rhs) {
            if lNum < rNum { return .orderedAscending }
            if lNum > rNum { return .orderedDescending }
            return .orderedSame
        }
        let lDigits = String(lhs.prefix(while: { $0.isASCII && $0.isNumber }))
        let rDigits = String(rhs.prefix(while: { $0.isASCII && $0.isNumber }))
        if let lNum = UInt64(lDigits), let rNum = UInt64(rDigits), lNum != rNum {
            return lNum < rNum ? .orderedAscending : .orderedDescending
        }
        return lhs.compare(rhs, options: [.numeric, .caseInsensitive])
    }

    public static func compareShortVersions(_ lhsRaw: String, _ rhsRaw: String) -> ComparisonResult {
        let lhs = splitVersionCoreAndPrerelease(lhsRaw)
        let rhs = splitVersionCoreAndPrerelease(rhsRaw)
        let count = max(lhs.core.count, rhs.core.count)
        for idx in 0..<count {
            let lSeg = idx < lhs.core.count ? lhs.core[idx] : "0"
            let rSeg = idx < rhs.core.count ? rhs.core[idx] : "0"
            let cmp = compareSegment(lSeg, rSeg)
            if cmp != .orderedSame {
                return cmp
            }
        }
        switch (lhs.prerelease, rhs.prerelease) {
        case (nil, nil):
            return .orderedSame
        case (.some, nil):
            return .orderedAscending
        case (nil, .some):
            return .orderedDescending
        case let (.some(lPre), .some(rPre)):
            let preCount = max(lPre.count, rPre.count)
            for idx in 0..<preCount {
                if idx >= lPre.count { return .orderedAscending }
                if idx >= rPre.count { return .orderedDescending }
                let cmp = compareSegment(lPre[idx], rPre[idx])
                if cmp != .orderedSame {
                    return cmp
                }
            }
            return .orderedSame
        }
    }

    public static func compareBuildVersions(_ lhsRaw: String, _ rhsRaw: String) -> ComparisonResult {
        let separators = CharacterSet(charactersIn: ".-_ ")
        let lhsParts = stripLeadingV(lhsRaw).components(separatedBy: separators).filter { !$0.isEmpty }
        let rhsParts = stripLeadingV(rhsRaw).components(separatedBy: separators).filter { !$0.isEmpty }
        if lhsParts.isEmpty && rhsParts.isEmpty {
            return .orderedSame
        }
        let count = max(lhsParts.count, rhsParts.count)
        for idx in 0..<count {
            let lPart = idx < lhsParts.count ? lhsParts[idx] : "0"
            let rPart = idx < rhsParts.count ? rhsParts[idx] : "0"
            let cmp = compareSegment(lPart, rPart)
            if cmp != .orderedSame {
                return cmp
            }
        }
        return .orderedSame
    }

    public static func evaluate(
        remoteVersion: String?,
        remoteBuild: String?,
        installed: LCInstalledAppRecord?
    ) -> LCSourceInstallState {
        guard let installed else {
            return .notInstalled
        }
        let rVer = (remoteVersion ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if rVer.isEmpty {
            return .installed(installedVersion: installed.shortVersion, installedBuild: installed.buildVersion)
        }
        let shortCmp = compareShortVersions(rVer, installed.shortVersion)
        if shortCmp == .orderedDescending {
            return .updateAvailable(installedVersion: installed.shortVersion, installedBuild: installed.buildVersion)
        }
        if shortCmp == .orderedAscending {
            return .installed(installedVersion: installed.shortVersion, installedBuild: installed.buildVersion)
        }
        let rBuild = (remoteBuild ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let iBuild = (installed.buildVersion ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if rBuild.isEmpty {
            return .installed(installedVersion: installed.shortVersion, installedBuild: installed.buildVersion)
        }
        if iBuild.isEmpty {
            return .updateAvailable(installedVersion: installed.shortVersion, installedBuild: installed.buildVersion)
        }
        if compareBuildVersions(rBuild, iBuild) == .orderedDescending {
            return .updateAvailable(installedVersion: installed.shortVersion, installedBuild: installed.buildVersion)
        }
        return .installed(installedVersion: installed.shortVersion, installedBuild: installed.buildVersion)
    }

    public static func isPreferredRecord(_ candidate: LCInstalledAppRecord, over existing: LCInstalledAppRecord) -> Bool {
        let shortCmp = compareShortVersions(candidate.shortVersion, existing.shortVersion)
        if shortCmp != .orderedSame {
            return shortCmp == .orderedDescending
        }
        let cBuild = candidate.buildVersion ?? ""
        let eBuild = existing.buildVersion ?? ""
        if !cBuild.isEmpty || !eBuild.isEmpty {
            let buildCmp = compareBuildVersions(cBuild.isEmpty ? "0" : cBuild, eBuild.isEmpty ? "0" : eBuild)
            if buildCmp != .orderedSame {
                return buildCmp == .orderedDescending
            }
        }
        if candidate.isShared != existing.isShared {
            return candidate.isShared
        }
        return false
    }

    public static func recordsFromAppBundle(
        at folder: URL,
        isShared: Bool,
        fallbackBundleID: String? = nil,
        excludedBundleIDs: Set<String> = ["com.kdt.livecontainer", "com.sidestore.sidestore"]
    ) -> [LCInstalledAppRecord] {
        let infoPlist = NSDictionary(contentsOf: folder.appendingPathComponent("Info.plist")) as? [String: Any]
        let lcInfoPlist = NSDictionary(contentsOf: folder.appendingPathComponent("LCAppInfo.plist")) as? [String: Any]

        let rawShort = plistString(infoPlist?["CFBundleShortVersionString"])
        let rawBuild = plistString(infoPlist?["CFBundleVersion"])
        let shortVersion = !rawShort.isEmpty ? rawShort : rawBuild
        guard !shortVersion.isEmpty else {
            return []
        }
        let buildVersion: String? = rawBuild.isEmpty ? nil : rawBuild

        var candidateIDs: [String] = []
        let originalID = normalizeBundleIdentifier(lcInfoPlist?["LCOrignalBundleIdentifier"] as? String)
        let lcSavedID = normalizeBundleIdentifier(infoPlist?["LCBundleIdentifier"] as? String)
        let cfBundleID = normalizeBundleIdentifier(infoPlist?["CFBundleIdentifier"] as? String)
        let useLCBundleID = (lcInfoPlist?["doUseLCBundleId"] as? Bool) ?? false
        let fallbackID = normalizeBundleIdentifier(fallbackBundleID)

        for id in [originalID, lcSavedID, fallbackID] where !id.isEmpty && id != "unknown" && id != "?" {
            if !excludedBundleIDs.contains(id) && !candidateIDs.contains(id) {
                candidateIDs.append(id)
            }
        }
        if !cfBundleID.isEmpty && cfBundleID != "unknown" && !(useLCBundleID && !originalID.isEmpty) {
            if !excludedBundleIDs.contains(cfBundleID) && !candidateIDs.contains(cfBundleID) {
                candidateIDs.append(cfBundleID)
            }
        }

        return candidateIDs.map { id in
            LCInstalledAppRecord(
                bundleIdentifier: id,
                shortVersion: shortVersion,
                buildVersion: buildVersion,
                isShared: isShared
            )
        }
    }

    public static func scanInstalledBundles(
        roots: [(url: URL, isShared: Bool)],
        extraRecords: [LCInstalledAppRecord] = [],
        excludedBundleIDs: Set<String> = ["com.kdt.livecontainer", "com.sidestore.sidestore"]
    ) -> [String: LCInstalledAppRecord] {
        var merged: [String: LCInstalledAppRecord] = [:]
        func merge(_ record: LCInstalledAppRecord) {
            let key = record.bundleIdentifier
            guard !key.isEmpty, !excludedBundleIDs.contains(key) else { return }
            if let existing = merged[key] {
                if isPreferredRecord(record, over: existing) {
                    merged[key] = record
                }
            } else {
                merged[key] = record
            }
        }

        for record in extraRecords {
            merge(record)
        }

        let fm = FileManager.default
        var visitedPaths = Set<String>()
        for (rootURL, isShared) in roots {
            let resolvedPath = rootURL.resolvingSymlinksInPath().standardizedFileURL.path
            guard visitedPaths.insert(resolvedPath).inserted else {
                continue
            }
            guard let entries = try? fm.contentsOfDirectory(atPath: resolvedPath) else {
                continue
            }
            for entry in entries where entry.hasSuffix(".app") {
                let appFolder = URL(fileURLWithPath: resolvedPath).appendingPathComponent(entry)
                for record in recordsFromAppBundle(
                    at: appFolder,
                    isShared: isShared,
                    excludedBundleIDs: excludedBundleIDs
                ) {
                    merge(record)
                }
            }
        }
        return merged
    }
}

public struct LCSourceExpansionStore {
    public static let defaultsKey = "LCAltStoreSourceExpansionStates"
    private let defaults: UserDefaults
    public private(set) var states: [String: Bool]

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        var loaded: [String: Bool] = [:]
        if let raw = defaults.dictionary(forKey: Self.defaultsKey) {
            for (k, v) in raw {
                if let b = v as? Bool {
                    loaded[k] = b
                } else if let n = v as? NSNumber {
                    loaded[k] = n.boolValue
                }
            }
        }
        self.states = loaded
    }

    public static func canonicalKey(for url: URL) -> String {
        var s = url.absoluteString.trimmingCharacters(in: .whitespacesAndNewlines)
        while s.count > 1 && s.hasSuffix("/") {
            s.removeLast()
        }
        return s
    }

    public func isExpanded(_ url: URL) -> Bool {
        let key = Self.canonicalKey(for: url)
        return states[key] ?? true
    }

    public mutating func setExpanded(_ expanded: Bool, for url: URL) {
        let key = Self.canonicalKey(for: url)
        states[key] = expanded
        persist()
    }

    @discardableResult
    public mutating func toggleExpanded(for url: URL) -> Bool {
        let next = !isExpanded(url)
        setExpanded(next, for: url)
        return next
    }

    public mutating func ensureDefaultExpanded(for url: URL) {
        let key = Self.canonicalKey(for: url)
        if states[key] == nil {
            states[key] = true
            persist()
        }
    }

    public mutating func removeState(for url: URL) {
        let key = Self.canonicalKey(for: url)
        if states.removeValue(forKey: key) != nil {
            persist()
        }
    }

    private func persist() {
        defaults.set(states, forKey: Self.defaultsKey)
    }
}

public enum LCSourceFeedFlexibleValue {
    public static func decodeString<K: CodingKey>(from container: KeyedDecodingContainer<K>, forKey key: K) -> String? {
        if let str = try? container.decodeIfPresent(String.self, forKey: key) {
            let trimmed = str.trimmingCharacters(in: .whitespacesAndNewlines)
            return trimmed.isEmpty ? nil : trimmed
        }
        if let i64 = try? container.decodeIfPresent(Int64.self, forKey: key) {
            return String(i64)
        }
        if let u64 = try? container.decodeIfPresent(UInt64.self, forKey: key) {
            return String(u64)
        }
        if let dbl = try? container.decodeIfPresent(Double.self, forKey: key) {
            if dbl.rounded(.towardZero) == dbl {
                return String(Int64(dbl))
            }
            return String(dbl)
        }
        return nil
    }

    public static func resolveBuildVersion(primary: String?, secondary: String?, fallback: String? = nil) -> String? {
        for candidate in [primary, secondary, fallback] {
            if let val = candidate?.trimmingCharacters(in: .whitespacesAndNewlines), !val.isEmpty {
                return val
            }
        }
        return nil
    }
}

public enum LCSourceDefaultSeeder {
    public static let seededFlagKey = "LCSeededLocalHomeSourceV1"
    public static let sourcesListKey = "LCAltStoreSourceURLs"
    public static let defaultHomeSourceURLString = "http://10.0.0.130:18766/source.json"

    @discardableResult
    public static func seedDefaultHomeSourceIfNeeded(
        standardDefaults: UserDefaults = .standard,
        appGroupDefaults: UserDefaults = .standard
    ) -> [String] {
        var stored = standardDefaults.array(forKey: sourcesListKey) as? [String] ?? []
        let hasStoredArray = standardDefaults.object(forKey: sourcesListKey) != nil
        let alreadySeeded = appGroupDefaults.bool(forKey: seededFlagKey)
            && (standardDefaults.bool(forKey: seededFlagKey) || hasStoredArray)

        guard !alreadySeeded else {
            return stored
        }

        if let defaultURL = URL(string: defaultHomeSourceURLString) {
            let targetCanonical = LCSourceExpansionStore.canonicalKey(for: defaultURL).lowercased()
            let exists = stored.contains { raw in
                guard let u = URL(string: raw) else { return false }
                return LCSourceExpansionStore.canonicalKey(for: u).lowercased() == targetCanonical
            }
            if !exists {
                stored.insert(defaultHomeSourceURLString, at: 0)
            }
        }

        standardDefaults.set(stored, forKey: sourcesListKey)
        standardDefaults.set(true, forKey: seededFlagKey)
        appGroupDefaults.set(true, forKey: seededFlagKey)
        return stored
    }
}

public struct LCSourceBatchCandidate: Equatable {
    public let bundleIdentifier: String
    public let remoteVersion: String?
    public let remoteBuild: String?
    public let hasDownloadURL: Bool

    public init(bundleIdentifier: String, remoteVersion: String?, remoteBuild: String?, hasDownloadURL: Bool) {
        self.bundleIdentifier = bundleIdentifier
        self.remoteVersion = remoteVersion
        self.remoteBuild = remoteBuild
        self.hasDownloadURL = hasDownloadURL
    }
}

public enum LCSourceBatchUpdatePlanner {
    private static func isNewerCandidate(_ lhs: LCSourceBatchCandidate, than rhs: LCSourceBatchCandidate) -> Bool {
        let lhsVer = lhs.remoteVersion ?? "0"
        let rhsVer = rhs.remoteVersion ?? "0"
        let shortCmp = LCSourceVersionComparator.compareShortVersions(lhsVer, rhsVer)
        if shortCmp != .orderedSame {
            return shortCmp == .orderedDescending
        }
        let lhsBuild = lhs.remoteBuild ?? "0"
        let rhsBuild = rhs.remoteBuild ?? "0"
        return LCSourceVersionComparator.compareBuildVersions(lhsBuild, rhsBuild) == .orderedDescending
    }

    private static func selectIndices(
        candidates: [LCSourceBatchCandidate],
        installed: [String: LCInstalledAppRecord],
        predicate: (LCSourceInstallState) -> Bool
    ) -> [Int] {
        var chosenByBundleID: [String: (index: Int, candidate: LCSourceBatchCandidate)] = [:]
        var orderedKeys: [String] = []

        for (index, candidate) in candidates.enumerated() {
            guard candidate.hasDownloadURL else { continue }
            let key = LCSourceVersionComparator.normalizeBundleIdentifier(candidate.bundleIdentifier)
            guard !key.isEmpty else { continue }
            let state = LCSourceVersionComparator.evaluate(
                remoteVersion: candidate.remoteVersion,
                remoteBuild: candidate.remoteBuild,
                installed: installed[key]
            )
            guard predicate(state) else { continue }

            if let existing = chosenByBundleID[key] {
                if isNewerCandidate(candidate, than: existing.candidate) {
                    chosenByBundleID[key] = (index, candidate)
                }
            } else {
                chosenByBundleID[key] = (index, candidate)
                orderedKeys.append(key)
            }
        }

        return orderedKeys.compactMap { chosenByBundleID[$0]?.index }
    }

    public static func selectInstallableIndices(
        candidates: [LCSourceBatchCandidate],
        installed: [String: LCInstalledAppRecord]
    ) -> [Int] {
        selectIndices(candidates: candidates, installed: installed) { state in
            state == .notInstalled
        }
    }

    public static func selectUpdatableIndices(
        candidates: [LCSourceBatchCandidate],
        installed: [String: LCInstalledAppRecord]
    ) -> [Int] {
        selectIndices(candidates: candidates, installed: installed) { state in
            if case .updateAvailable = state {
                return true
            }
            return false
        }
    }
}
'''
    path.write_text(content, encoding="utf-8")
    print(f"Wrote: {path}")


def write_side_store_cert_auto_sync(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Utilities/LCSideStoreCertAutoSync.swift"
    content = '''//
//  LCSideStoreCertAutoSync.swift
//  LiveContainerSwiftUI
//

import Foundation
import CoreFoundation
import CryptoKit
import Security

public enum LCSideStoreCertAutoSync {
    public static let darwinNotificationName = "com.kdt.livecontainer.sidestoreCertSynced"
    public static let syncedPlistFileName = "LCSideStoreSyncedCertificate.plist"
    public static let manuallyRemovedDigestKey = "LCManuallyRemovedCertSHA256"
    public static let localDidSyncNotification = Notification.Name("LCCertificateDidAutoSyncNotification")

    private static var didRegisterDarwinObserver = false

    private static let darwinCallback: CFNotificationCallback = { _, _, _, _, _ in
        DispatchQueue.main.async {
            _ = LCSideStoreCertAutoSync.syncIfNeeded()
        }
    }

    public static func registerDarwinObserverIfNeeded() {
        guard !didRegisterDarwinObserver else { return }
        didRegisterDarwinObserver = true
        CFNotificationCenterAddObserver(
            CFNotificationCenterGetDarwinNotifyCenter(),
            nil,
            darwinCallback,
            darwinNotificationName as CFString,
            nil,
            .deliverImmediately
        )
    }

    private struct CandidateCertificate {
        let data: Data
        let password: String
    }

    private static func sha256Hex(of data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    private static func loadCandidateFromAppGroupPlist() -> CandidateCertificate? {
        var urls: [URL] = []
        if let groupRoot = LCSharedUtils.appGroupPath() {
            urls.append(groupRoot.appendingPathComponent(syncedPlistFileName))
        }
        let fallbackGroupRoot = LCPath.lcGroupDocPath.deletingLastPathComponent()
        let fallbackURL = fallbackGroupRoot.appendingPathComponent(syncedPlistFileName)
        if !urls.contains(fallbackURL) {
            urls.append(fallbackURL)
        }

        let fm = FileManager.default
        for fileURL in urls where fm.fileExists(atPath: fileURL.path) {
            if let dict = NSDictionary(contentsOf: fileURL) as? [String: Any],
               let p12Data = dict["LCCertificateData"] as? Data,
               !p12Data.isEmpty {
                let pwd = (dict["LCCertificatePassword"] as? String) ?? ""
                return CandidateCertificate(data: p12Data, password: pwd)
            }
        }
        return nil
    }

    private static func loadCandidateFromBuiltInSideStoreKeychain() -> CandidateCertificate? {
        guard UserDefaults.sideStoreExist() else { return nil }
        let certQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: "signingCertificate",
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
            kSecAttrService as String: "com.kdt.livecontainer",
            kSecAttrSynchronizable as String: kSecAttrSynchronizableAny
        ]
        var certItem: CFTypeRef?
        let certStatus = SecItemCopyMatching(certQuery as CFDictionary, &certItem)
        guard certStatus == errSecSuccess, let certData = certItem as? Data, !certData.isEmpty else {
            return nil
        }

        let pwdQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: "signingCertificatePassword",
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
            kSecAttrService as String: "com.kdt.livecontainer",
            kSecAttrSynchronizable as String: kSecAttrSynchronizableAny
        ]
        var pwdItem: CFTypeRef?
        var password = ""
        if SecItemCopyMatching(pwdQuery as CFDictionary, &pwdItem) == errSecSuccess,
           let pwdData = pwdItem as? Data,
           let decoded = String(data: pwdData, encoding: .utf8) {
            password = decoded
        }
        return CandidateCertificate(data: certData, password: password)
    }

    public static func applyCertificate(data: Data, password: String) {
        LCUtils.appGroupUserDefault.set(data, forKey: "LCCertificateData")
        LCUtils.appGroupUserDefault.set(password, forKey: "LCCertificatePassword")
        LCUtils.appGroupUserDefault.set(NSDate.now, forKey: "LCCertificateUpdateDate")
        LCUtils.appGroupUserDefault.removeObject(forKey: manuallyRemovedDigestKey)
        UserDefaults.standard.set(password, forKey: "LCCertificatePassword")
        if let appGroupID = LCSharedUtils.appGroupID(), !appGroupID.isEmpty, appGroupID != "Unknown" {
            UserDefaults.standard.set(appGroupID, forKey: "LCAppGroupID")
        }
        if Thread.isMainThread {
            NotificationCenter.default.post(name: localDidSyncNotification, object: nil)
        } else {
            DispatchQueue.main.async {
                NotificationCenter.default.post(name: localDidSyncNotification, object: nil)
            }
        }
    }

    public static func recordManualCertificateRemoval(existingData: Data?) {
        if let existingData, !existingData.isEmpty {
            LCUtils.appGroupUserDefault.set(sha256Hex(of: existingData), forKey: manuallyRemovedDigestKey)
        }
    }

    @discardableResult
    public static func handleCertificateCallbackURL(_ url: URL) -> Bool {
        guard url.host?.lowercased() == "certificate",
              let components = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            return false
        }
        let queryItems = components.queryItems?.reduce(into: [String: String]()) { $0[$1.name.lowercased()] = $1.value } ?? [:]
        guard let encodedCert = queryItems["cert"]?.removingPercentEncoding ?? queryItems["cert"],
              let certData = Data(base64Encoded: encodedCert),
              !certData.isEmpty else {
            return false
        }
        let password = queryItems["password"]?.removingPercentEncoding ?? queryItems["password"] ?? ""
        guard LCUtils.getCertTeamId(withKeyData: certData, password: password) != nil else {
            return false
        }
        applyCertificate(data: certData, password: password)
        NSLog("[LC] Imported JIT-Less certificate via callback URL")
        return true
    }

    @discardableResult
    public static func syncIfNeeded(ignoreManualRemovalBlock: Bool = false) -> Bool {
        if DataManager.shared.model.multiLCStatus == 2 {
            return false
        }
        let hostTeamId = LCSharedUtils.teamIdentifier()?.trimmingCharacters(in: .whitespacesAndNewlines)
        let existingData = LCUtils.certificateData()
        let existingPwd = LCSharedUtils.certificatePassword()
        let currentValid: Bool = {
            guard let existingData, !existingData.isEmpty, let existingPwd else { return false }
            guard let certTeam = LCUtils.getCertTeamId(withKeyData: existingData, password: existingPwd) else { return false }
            if let hostTeamId, !hostTeamId.isEmpty, hostTeamId != "Unknown" {
                return certTeam == hostTeamId
            }
            return true
        }()

        var candidates: [CandidateCertificate] = []
        if let groupCandidate = loadCandidateFromAppGroupPlist() {
            candidates.append(groupCandidate)
        }
        if let keychainCandidate = loadCandidateFromBuiltInSideStoreKeychain() {
            if !candidates.contains(where: { $0.data == keychainCandidate.data && $0.password == keychainCandidate.password }) {
                candidates.append(keychainCandidate)
            }
        }

        let removedDigest = ignoreManualRemovalBlock ? nil : LCUtils.appGroupUserDefault.string(forKey: manuallyRemovedDigestKey)

        for candidate in candidates {
            guard let candidateTeam = LCUtils.getCertTeamId(withKeyData: candidate.data, password: candidate.password) else {
                continue
            }
            if let hostTeamId, !hostTeamId.isEmpty, hostTeamId != "Unknown", candidateTeam != hostTeamId {
                continue
            }
            let candidateDigest = sha256Hex(of: candidate.data)
            if let removedDigest, removedDigest == candidateDigest {
                continue
            }
            if currentValid, let existingData, existingData == candidate.data, existingPwd == candidate.password {
                return false
            }
            applyCertificate(data: candidate.data, password: candidate.password)
            NSLog("[LC] Auto-synced JIT-Less certificate from SideStore")
            return true
        }
        return false
    }
}
'''
    path.write_text(content, encoding="utf-8")
    print(f"Wrote: {path}")


def patch_app_entry_and_tab_view(lc_root: Path) -> None:
    app_path = lc_root / "LiveContainerSwiftUI/App/LiveContainerSwiftUIApp.swift"
    target_init = """    init() {
        let fm = FileManager()"""
    replacement_init = """    init() {
        LCSideStoreCertAutoSync.registerDarwinObserverIfNeeded()
        _ = LCSideStoreCertAutoSync.syncIfNeeded()
        let fm = FileManager()"""
    patch_file(app_path, [(target_init, replacement_init)])

    tab_path = lc_root / "LiveContainerSwiftUI/Views/LCTabView.swift"
    target_task = """        .task {
            closeDuplicatedWindow()"""
    replacement_task = """        .task {
            _ = LCSideStoreCertAutoSync.syncIfNeeded()
            closeDuplicatedWindow()"""

    target_open_url = """        .onOpenURL { url in
            dispatchURL(url: url)
        }"""
    replacement_open_url = """        .onChange(of: scenePhase) { newPhase in
            if newPhase == .active {
                _ = LCSideStoreCertAutoSync.syncIfNeeded()
            }
        }
        .onOpenURL { url in
            dispatchURL(url: url)
        }"""

    target_dispatch = """            if url.scheme?.lowercased() == "sidestore" {
                sharedModel.selectedTab = .apps
                break
            }
            
            guard let host = url.host?.lowercased() else {
                return
            }
            
            switch host {
            case "livecontainer-launch", "install", "open-web-page", "open-url":
                sharedModel.selectedTab = .apps
            case "certificate":
                sharedModel.selectedTab = .settings"""
    replacement_dispatch = """            if url.scheme?.lowercased() == "sidestore" {
                if UserDefaults.sideStoreExist() {
                    UserDefaults.standard.setValue(url.absoluteString, forKey: "launchAppUrlScheme")
                    let delegate = sharedModel.apps.first(where: { $0.delegate != nil })?.delegate
                        ?? sharedModel.hiddenApps.first(where: { $0.delegate != nil })?.delegate
                    LCUtils.openSideStore(delegate: delegate, urlStr: url.absoluteString)
                    return
                }
                sharedModel.selectedTab = .apps
                break
            }
            
            guard let host = url.host?.lowercased() else {
                return
            }
            
            switch host {
            case "livecontainer-launch", "install", "open-web-page", "open-url":
                sharedModel.selectedTab = .apps
            case "certificate":
                if LCSideStoreCertAutoSync.handleCertificateCallbackURL(url) {
                    return
                }
                sharedModel.selectedTab = .settings"""
    patch_file(
        tab_path,
        [
            (target_task, replacement_task),
            (target_open_url, replacement_open_url),
            (target_dispatch, replacement_dispatch),
        ],
    )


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
        let newBundleId = (newAppInfo.bundleIdentifier() ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let newBundleIdLower = newBundleId.lowercased()

        func bundleIdentifiers(at folder: URL) -> Set<String> {
            var ids = Set<String>()
            if let info = NSDictionary(contentsOf: folder.appendingPathComponent("Info.plist")) as? [String: Any] {
                if let id = info["CFBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(id.trimmingCharacters(in: .whitespacesAndNewlines).lowercased())
                }
                if let id = info["LCBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(id.trimmingCharacters(in: .whitespacesAndNewlines).lowercased())
                }
            }
            if let info = NSDictionary(contentsOf: folder.appendingPathComponent("LCAppInfo.plist")) as? [String: Any] {
                if let id = info["LCOrignalBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(id.trimmingCharacters(in: .whitespacesAndNewlines).lowercased())
                }
            }
            return ids
        }

        let memoryHits = (sharedModel.apps + sharedModel.hiddenApps).filter { app in
            if app.isBuiltInSideStore {
                return false
            }
            let id = (app.appInfo.bundleIdentifier() ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            return !newBundleIdLower.isEmpty && id == newBundleIdLower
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
        } else if !newBundleIdLower.isEmpty {
            let roots: [(URL, Bool)] = [(LCPath.lcGroupBundlePath, true), (LCPath.bundlePath, false)]
            scanRoots: for (base, shared) in roots {
                guard let names = try? fm.contentsOfDirectory(atPath: base.path) else {
                    continue
                }
                for name in names where name.hasSuffix(".app") {
                    let folder = base.appendingPathComponent(name)
                    if bundleIdentifiers(at: folder).contains(newBundleIdLower) {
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
            var oldVersion = matchedModel?.formattedVersion ?? "?"
            if matchedModel == nil, let folder = matchedFolder,
               let info = NSDictionary(contentsOf: folder.appendingPathComponent("Info.plist")) as? [String: Any] {
                if let name = info["CFBundleDisplayName"] as? String, !name.isEmpty {
                    oldName = name
                } else if let name = info["CFBundleName"] as? String, !name.isEmpty {
                    oldName = name
                }
                oldVersion = LCSourceVersionComparator.formatVersion(
                    shortVersion: (info["CFBundleShortVersionString"] as? String) ?? (info["CFBundleShortVersionString"] as? NSNumber)?.stringValue,
                    buildVersion: (info["CFBundleVersion"] as? String) ?? (info["CFBundleVersion"] as? NSNumber)?.stringValue
                )
            }
            let newVersion = LCSourceVersionComparator.formatVersion(
                shortVersion: newAppInfo.version(),
                buildVersion: newAppInfo.buildVersion()
            )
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
    target_appear = """            .onAppear {
                if !didAppear {
                    onAppear()
                }
            }"""
    replacement_appear = """            .onAppear {
                onAppear()
                _ = LCSideStoreCertAutoSync.syncIfNeeded()
                reloadInstalledAppMetadataFromDisk()
            }
            .onForeground {
                _ = LCSideStoreCertAutoSync.syncIfNeeded()
                reloadInstalledAppMetadataFromDisk()
            }
            .onChange(of: sharedModel.apps) { apps in
                for app in apps where app.delegate == nil {
                    app.delegate = self
                }
            }
            .onChange(of: sharedModel.hiddenApps) { apps in
                for app in apps where app.delegate == nil {
                    app.delegate = self
                }
            }"""

    target_on_appear_fn = """    func onAppear() {
        for app in sharedModel.apps {
            app.delegate = self
        }
        for app in sharedModel.hiddenApps {
            app.delegate = self
        }
        didAppear = true
    }"""
    replacement_on_appear_fn = """    func onAppear() {
        for app in sharedModel.apps {
            app.delegate = self
        }
        for app in sharedModel.hiddenApps {
            app.delegate = self
        }
        didAppear = true
    }

    private func reloadInstalledAppMetadataFromDisk() {
        for app in (sharedModel.apps + sharedModel.hiddenApps) where !app.isBuiltInSideStore {
            if app.appInfo.reloadBundleMetadata() {
                app.objectWillChange.send()
            }
        }
    }"""

    target_guard_url = """    func installFromUrl(urlStr: String) async {
        // ignore any install request if we are installing another app
        if self.installprogressVisible {
            return
        }"""
    replacement_guard_url = """    func installFromUrl(urlStr: String) async {
        // ignore any install request if we are installing another app
        if self.installprogressVisible || sharedModel.isInstallingApp {
            return
        }
        await MainActor.run {
            sharedModel.isInstallingApp = true
        }
        defer {
            Task { @MainActor in
                sharedModel.isInstallingApp = false
            }
        }"""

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
                finalNewApp.isShared = matchedShared
                if let appToReplace {
                    finalNewApp.remark = appToReplace.appInfo.remark
                }
                finalNewApp.clearIconCache()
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
                    if let idx = sharedModel.hiddenApps.firstIndex(where: { $0 == appToReplace }) {
                        sharedModel.hiddenApps[idx] = newAppModel
                    } else {
                        sharedModel.hiddenApps.removeAll { $0 == appToReplace }
                        sharedModel.hiddenApps.append(newAppModel)
                    }
                } else {
                    if let idx = sharedModel.apps.firstIndex(where: { $0 == appToReplace }) {
                        sharedModel.apps[idx] = newAppModel
                    } else {
                        sharedModel.apps.removeAll { $0 == appToReplace }
                        sharedModel.apps.append(newAppModel)
                    }
                }
                if !newAppModel.uiIsHidden,
                   let urlSchemes = finalNewApp.urlSchemes() as? [Any],
                   !urlSchemes.isEmpty,
                   let sharedDefaults = UserDefaults.lcShared() {
                    sharedDefaults.mutableArrayValue(forKey: "LCGuestURLSchemes").addObjects(from: urlSchemes)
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

    patch_file(
        path,
        [
            (target_appear, replacement_appear),
            (target_on_appear_fn, replacement_on_appear_fn),
            (
                """        // patch and sign it
        var signError : String? = nil""",
                """        // patch and sign it
        _ = LCSideStoreCertAutoSync.syncIfNeeded()
        var signError : String? = nil""",
            ),
            (target, replacement),
            (target_guard_url, replacement_guard_url),
        ],
    )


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

    banner_view_path = lc_root / "LiveContainerSwiftUI/Views/AppList/LCAppBanner/LCAppBannerView.swift"
    target_ver_label = """        versionLabel.text = "\\(model.version) - \\(model.bundleIdentifier)" """.rstrip()
    replacement_ver_label = """        versionLabel.text = "\\(model.formattedVersion) • \\(model.bundleIdentifier)" """.rstrip()
    target_a11y = """        var accessibilityParts = [model.displayName, "\\(model.version) - \\(model.bundleIdentifier)"]"""
    replacement_a11y = """        var accessibilityParts = [model.displayName, "\\(model.formattedVersion) • \\(model.bundleIdentifier)"]"""
    patch_file(
        banner_view_path,
        [
            (target_ver_label, replacement_ver_label),
            (target_a11y, replacement_a11y),
        ],
    )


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

    target_init = """    init() {
        _certificateDataFound = State(initialValue: LCSharedUtils.certificatePassword() != nil)
        _store = State(initialValue: LCUtils.store())
    }"""
    replacement_init = """    init() {
        _ = LCSideStoreCertAutoSync.syncIfNeeded()
        _certificateDataFound = State(initialValue: LCUtils.certificateData() != nil && LCSharedUtils.certificatePassword() != nil)
        _store = State(initialValue: LCUtils.store())
    }"""

    target_host_update = """                        NavigationLink {
                            LCJITLessDiagnoseView()
                        } label: {
                            Text("lc.settings.jitlessDiagnose".loc)
                        }"""
    replacement_host_update = """                        NavigationLink {
                            LCJITLessDiagnoseView()
                        } label: {
                            Text("lc.settings.jitlessDiagnose".loc)
                        }

                        Button {
                            LCUtils.triggerHostSelfUpdate()
                        } label: {
                            Label("lc.settings.upgradeSelf".loc, systemImage: "arrow.up.circle")
                        }"""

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

    target_appear = """        .onAppear() {
            if !isViewAppeared {
                guard sharedModel.selectedTab == .settings, let link = sharedModel.deepLink else { return }
                sharedModel.deepLink = nil
                handleURL(url: link)
                isViewAppeared = true
            }
        }"""
    replacement_appear = """        .onAppear() {
            _ = LCSideStoreCertAutoSync.syncIfNeeded()
            certificateDataFound = (LCUtils.certificateData() != nil && LCSharedUtils.certificatePassword() != nil)
            if !isViewAppeared {
                guard sharedModel.selectedTab == .settings, let link = sharedModel.deepLink else { return }
                sharedModel.deepLink = nil
                handleURL(url: link)
                isViewAppeared = true
            }
        }
        .onForeground {
            _ = LCSideStoreCertAutoSync.syncIfNeeded()
            certificateDataFound = (LCUtils.certificateData() != nil && LCSharedUtils.certificatePassword() != nil)
        }
        .onReceive(NotificationCenter.default.publisher(for: LCSideStoreCertAutoSync.localDidSyncNotification)) { _ in
            certificateDataFound = (LCUtils.certificateData() != nil && LCSharedUtils.certificatePassword() != nil)
        }"""

    target_cert_funcs = """    func importCertificateFromSideStore() async {
        if UserDefaults.sideStoreExist() {
            if let ans = await certificateImportFromBuiltInSideStoreAlert.open(), ans {"""
    replacement_cert_funcs = """    func importCertificateFromSideStore() async {
        if UserDefaults.sideStoreExist() {
            if LCSideStoreCertAutoSync.syncIfNeeded(ignoreManualRemovalBlock: true)
                || (LCUtils.certificateData() != nil && LCSharedUtils.certificatePassword() != nil) {
                certificateDataFound = true
                return
            }
            if true {"""

    target_cert_cb = """    func onSideStoreCertificateCallback(certificateData: Data, password: String) {
        LCUtils.appGroupUserDefault.set(certificateData, forKey: "LCCertificateData")
        LCUtils.appGroupUserDefault.set(password, forKey: "LCCertificatePassword")
        LCUtils.appGroupUserDefault.set(NSDate.now, forKey: "LCCertificateUpdateDate")
        certificateDataFound = true
    }
    
    func removeCertificate() async {
        guard let doRemove = await certificateRemoveAlert.open(), doRemove else {
            return
        }

        LCUtils.appGroupUserDefault.set(nil, forKey: "LCCertificateData")"""
    replacement_cert_cb = """    func onSideStoreCertificateCallback(certificateData: Data, password: String) {
        LCSideStoreCertAutoSync.applyCertificate(data: certificateData, password: password)
        certificateDataFound = true
    }
    
    func removeCertificate() async {
        guard let doRemove = await certificateRemoveAlert.open(), doRemove else {
            return
        }

        LCSideStoreCertAutoSync.recordManualCertificateRemoval(existingData: LCUtils.certificateData())
        LCUtils.appGroupUserDefault.set(nil, forKey: "LCCertificateData")
        UserDefaults.standard.removeObject(forKey: "LCCertificatePassword")"""

    patch_file(
        path,
        [
            (target_storage, replacement_storage),
            (target_init, replacement_init),
            (target_host_update, replacement_host_update),
            (target_section, replacement_section),
            (target_appear, replacement_appear),
            (target_cert_funcs, replacement_cert_funcs),
            (target_cert_cb, replacement_cert_cb),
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


def patch_sources_view(lc_root: Path) -> None:
    path = lc_root / "LiveContainerSwiftUI/Views/LCAltStoreSourcesView.swift"

    target_models = """struct AltStoreSourceApp: Identifiable, Hashable {
    let id = UUID()
    let name: String
    let bundleIdentifier: String
    let developerName: String?
    let subtitle: String?
    let description: String?
    let iconURL: URL?
    let tintColor: Color?
    let screenshots: [URL]
    let versions: [AltStoreSourceAppVersion]
    let latestVersion: AltStoreSourceAppVersion?
    let isBeta: Bool
}"""

    replacement_models = """struct AltStoreSourceApp: Identifiable, Hashable {
    let id: String
    let name: String
    let bundleIdentifier: String
    let developerName: String?
    let subtitle: String?
    let description: String?
    let iconURL: URL?
    let tintColor: Color?
    let screenshots: [URL]
    let versions: [AltStoreSourceAppVersion]
    let latestVersion: AltStoreSourceAppVersion?
    let isBeta: Bool
}"""

    target_responses = """private struct AltStoreSourceAppResponse: Decodable {
    let beta: Bool?
    let name: String?
    let bundleIdentifier: String?
    let developerName: String?
    let subtitle: String?
    let version: String?
    let versionDate: String?
    let versionDescription: String?
    let downloadURL: String?
    let localizedDescription: String?
    let iconURL: String?
    let tintColor: String?
    let screenshotURLs: [String]?
    let versions: [AltStoreSourceAppVersionResponse]?
    
    enum CodingKeys: String, CodingKey {
        case beta
        case name
        case bundleIdentifier
        case developerName
        case subtitle
        case version
        case versionDate
        case versionDescription
        case downloadURL
        case localizedDescription
        case iconURL
        case tintColor
        case screenshotURLs
        case versions
    }
}

private struct AltStoreSourceAppVersionResponse: Decodable {
    let version: String?
    let buildVersion: String?
    let date: String?
    let localizedDescription: String?
    let downloadURL: String?
    let size: Int64?
    
    enum CodingKeys: String, CodingKey {
        case version
        case buildVersion = "buildNumber"
        case date
        case localizedDescription
        case downloadURL
        case size
    }
}"""

    replacement_responses = """private struct AltStoreSourceAppResponse: Decodable {
    let beta: Bool?
    let name: String?
    let bundleIdentifier: String?
    let developerName: String?
    let subtitle: String?
    let version: String?
    let buildVersion: String?
    let versionDate: String?
    let versionDescription: String?
    let downloadURL: String?
    let localizedDescription: String?
    let iconURL: String?
    let tintColor: String?
    let screenshotURLs: [String]?
    let versions: [AltStoreSourceAppVersionResponse]?

    enum CodingKeys: String, CodingKey {
        case beta
        case name
        case bundleIdentifier
        case developerName
        case subtitle
        case version
        case buildVersion
        case buildNumber
        case versionDate
        case versionDescription
        case downloadURL
        case localizedDescription
        case iconURL
        case tintColor
        case screenshotURLs
        case versions
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        beta = try? c.decodeIfPresent(Bool.self, forKey: .beta)
        name = try? c.decodeIfPresent(String.self, forKey: .name)
        bundleIdentifier = try? c.decodeIfPresent(String.self, forKey: .bundleIdentifier)
        developerName = try? c.decodeIfPresent(String.self, forKey: .developerName)
        subtitle = try? c.decodeIfPresent(String.self, forKey: .subtitle)
        version = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .version)
        let bv = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .buildVersion)
        let bn = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .buildNumber)
        buildVersion = LCSourceFeedFlexibleValue.resolveBuildVersion(primary: bv, secondary: bn)
        versionDate = try? c.decodeIfPresent(String.self, forKey: .versionDate)
        versionDescription = try? c.decodeIfPresent(String.self, forKey: .versionDescription)
        downloadURL = try? c.decodeIfPresent(String.self, forKey: .downloadURL)
        localizedDescription = try? c.decodeIfPresent(String.self, forKey: .localizedDescription)
        iconURL = try? c.decodeIfPresent(String.self, forKey: .iconURL)
        tintColor = try? c.decodeIfPresent(String.self, forKey: .tintColor)
        screenshotURLs = try? c.decodeIfPresent([String].self, forKey: .screenshotURLs)
        versions = try? c.decodeIfPresent([AltStoreSourceAppVersionResponse].self, forKey: .versions)
    }
}

private struct AltStoreSourceAppVersionResponse: Decodable {
    let version: String?
    let buildVersion: String?
    let date: String?
    let localizedDescription: String?
    let downloadURL: String?
    let size: Int64?

    enum CodingKeys: String, CodingKey {
        case version
        case buildVersion
        case buildNumber
        case date
        case localizedDescription
        case downloadURL
        case size
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .version)
        let bv = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .buildVersion)
        let bn = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .buildNumber)
        buildVersion = LCSourceFeedFlexibleValue.resolveBuildVersion(primary: bv, secondary: bn)
        date = try? c.decodeIfPresent(String.self, forKey: .date)
        localizedDescription = try? c.decodeIfPresent(String.self, forKey: .localizedDescription)
        downloadURL = try? c.decodeIfPresent(String.self, forKey: .downloadURL)
        size = try? c.decodeIfPresent(Int64.self, forKey: .size)
    }
}"""

    target_vm = """    @Published private(set) var sources: [SourceItem] = []
    @Published var isRefreshingAll = false
    private let defaultsKey = "LCAltStoreSourceURLs"

    private let cacheDirectoryName = "AltStoreSourceCache"
    private var hasLoadedSources = false
    
    func loadSourcesIfNeeded() {
        guard !hasLoadedSources else { return }
        hasLoadedSources = true
        loadStoredSources()
        Task {
            await refreshAllSources()
        }
    }
    
    func addSource(from rawValue: String) async -> String? {
        guard let normalizedURL = normalizeSourceURL(from: rawValue) else {
            return "lc.sources.error.invalidUrl".loc
        }
        
        if sources.contains(where: { $0.url == normalizedURL }) {
            return "lc.sources.error.duplicate".loc
        }
        
        sources.append(SourceItem(url: normalizedURL, isLoading: true))
        persistSources()
        await refreshSource(url: normalizedURL)
        return nil
    }
    
    func removeSource(_ item: SourceItem) {
        sources.removeAll { $0.id == item.id }
        persistSources()
        removeCache(for: item.url)
    }
    
    func refreshSource(_ item: SourceItem) async {
        await refreshSource(url: item.url)
    }
    
    func refreshAllSources() async {
        guard !sources.isEmpty else {
            return
        }
        isRefreshingAll = true
        for url in sources.map({ $0.url }) {
            await refreshSource(url: url)
        }
        isRefreshingAll = false
    }
    
    private func refreshSource(url: URL) async {
        guard let index = sources.firstIndex(where: { $0.url == url }) else {
            return
        }
        sources[index].isLoading = true
        sources[index].error = nil
        let previousData = cachedData(for: url)
        do {
            let (source, data) = try await AltStoreSourceLoader.load(from: url)
            guard let sourceIndex = sources.firstIndex(where: { $0.url == url }) else {
                return
            }
            if let previousData, previousData == data {
                sources[sourceIndex].isLoading = false
                return
            }
            sources[sourceIndex].source = source
            sources[sourceIndex].isLoading = false
            storeCache(data, for: url)
        } catch {
            if let sourceIndex = sources.firstIndex(where: { $0.url == url }) {
                sources[sourceIndex].error = error.localizedDescription
                sources[sourceIndex].isLoading = false
            }
        }
    }"""

    replacement_vm = """    @Published private(set) var sources: [SourceItem] = []
    @Published var isRefreshingAll = false
    @Published private(set) var expansionStore = LCSourceExpansionStore()
    @Published private(set) var installedApps: [String: LCInstalledAppRecord] = [:]
    private let defaultsKey = "LCAltStoreSourceURLs"

    private let cacheDirectoryName = "AltStoreSourceCache"
    private var hasLoadedSources = false

    init() {
        loadStoredSources()
        refreshInstalledApps(sharedModel: DataManager.shared.model)
        if DataManager.shared.model.multiLCStatus != 2 && !sources.isEmpty {
            hasLoadedSources = true
            Task {
                await refreshAllSources()
            }
        }
    }

    private func planApps(
        from apps: [AltStoreSourceApp],
        selector: ([LCSourceBatchCandidate], [String: LCInstalledAppRecord]) -> [Int]
    ) -> [AltStoreSourceApp] {
        let candidates = apps.map { app in
            LCSourceBatchCandidate(
                bundleIdentifier: app.bundleIdentifier,
                remoteVersion: app.latestVersion?.version,
                remoteBuild: app.latestVersion?.buildVersion,
                hasDownloadURL: app.latestVersion?.downloadURL != nil
            )
        }
        let selectedIndices = selector(candidates, installedApps)
        return selectedIndices.map { apps[$0] }
    }

    func updatableApps() -> [AltStoreSourceApp] {
        let allApps = sources.compactMap(\\.source).flatMap(\\.apps)
        return planApps(from: allApps, selector: LCSourceBatchUpdatePlanner.selectUpdatableIndices)
    }

    func installableApps() -> [AltStoreSourceApp] {
        let allApps = sources.compactMap(\\.source).flatMap(\\.apps)
        return planApps(from: allApps, selector: LCSourceBatchUpdatePlanner.selectInstallableIndices)
    }

    func updatableApps(in item: SourceItem) -> [AltStoreSourceApp] {
        guard let source = item.source else { return [] }
        return planApps(from: source.apps, selector: LCSourceBatchUpdatePlanner.selectUpdatableIndices)
    }

    func installableApps(in item: SourceItem) -> [AltStoreSourceApp] {
        guard let source = item.source else { return [] }
        return planApps(from: source.apps, selector: LCSourceBatchUpdatePlanner.selectInstallableIndices)
    }

    func isSourceExpanded(_ url: URL) -> Bool {
        expansionStore.isExpanded(url)
    }

    func toggleExpansion(for url: URL) {
        _ = expansionStore.toggleExpanded(for: url)
    }

    func installState(for app: AltStoreSourceApp) -> LCSourceInstallState {
        let key = LCSourceVersionComparator.normalizeBundleIdentifier(app.bundleIdentifier)
        let record = installedApps[key]
        return LCSourceVersionComparator.evaluate(
            remoteVersion: app.latestVersion?.version,
            remoteBuild: app.latestVersion?.buildVersion,
            installed: record
        )
    }

    func refreshInstalledApps(sharedModel: SharedModel) {
        let fm = FileManager.default
        var memoryRecords: [LCInstalledAppRecord] = []
        for app in (sharedModel.apps + sharedModel.hiddenApps) where !app.isBuiltInSideStore {
            let isShared = app.uiIsShared || app.appInfo.isShared
            if let bundlePath = app.appInfo.bundlePath(), !bundlePath.isEmpty {
                guard fm.fileExists(atPath: bundlePath) else {
                    continue
                }
                _ = app.appInfo.reloadBundleMetadata()
                let folder = URL(fileURLWithPath: bundlePath)
                let diskRecords = LCSourceVersionComparator.recordsFromAppBundle(
                    at: folder,
                    isShared: isShared,
                    fallbackBundleID: app.appInfo.bundleIdentifier()
                )
                if !diskRecords.isEmpty {
                    memoryRecords.append(contentsOf: diskRecords)
                    continue
                }
            }
            let bid = LCSourceVersionComparator.normalizeBundleIdentifier(app.appInfo.bundleIdentifier())
            let ver = (app.appInfo.version() ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !bid.isEmpty && bid != "unknown" && bid != "?" && !ver.isEmpty && ver != "Unknown" && ver != "?" {
                memoryRecords.append(
                    LCInstalledAppRecord(
                        bundleIdentifier: bid,
                        shortVersion: ver,
                        buildVersion: app.buildVersion,
                        isShared: isShared
                    )
                )
            }
        }

        let roots: [(url: URL, isShared: Bool)] = [
            (LCPath.lcGroupBundlePath, true),
            (LCPath.docPath.appendingPathComponent("Shared/Applications"), true),
            (LCPath.bundlePath, false),
        ]
        let scanned = LCSourceVersionComparator.scanInstalledBundles(
            roots: roots,
            extraRecords: memoryRecords
        )
        if installedApps != scanned {
            installedApps = scanned
        }
    }

    func loadSourcesIfNeeded() {
        refreshInstalledApps(sharedModel: DataManager.shared.model)
        if !hasLoadedSources {
            hasLoadedSources = true
            if sources.isEmpty {
                loadStoredSources()
            }
            Task {
                await refreshAllSources()
            }
            return
        }
        let hasUnloadedSource = sources.contains { $0.source == nil && !$0.isLoading }
        if hasUnloadedSource && !isRefreshingAll {
            Task {
                await refreshAllSources()
            }
        }
    }

    func addSource(from rawValue: String) async -> String? {
        guard let normalizedURL = normalizeSourceURL(from: rawValue) else {
            return "lc.sources.error.invalidUrl".loc
        }

        if sources.contains(where: { $0.url == normalizedURL }) {
            return "lc.sources.error.duplicate".loc
        }

        expansionStore.ensureDefaultExpanded(for: normalizedURL)
        sources.append(SourceItem(url: normalizedURL, isLoading: true))
        persistSources()
        await refreshSource(url: normalizedURL)
        return nil
    }

    func removeSource(_ item: SourceItem) {
        sources.removeAll { $0.id == item.id }
        expansionStore.removeState(for: item.url)
        persistSources()
        removeCache(for: item.url)
    }

    func refreshSource(_ item: SourceItem) async {
        refreshInstalledApps(sharedModel: DataManager.shared.model)
        await refreshSource(url: item.url)
        refreshInstalledApps(sharedModel: DataManager.shared.model)
    }

    func refreshAllSources() async {
        refreshInstalledApps(sharedModel: DataManager.shared.model)
        guard !sources.isEmpty else {
            return
        }
        isRefreshingAll = true
        for url in sources.map({ $0.url }) {
            await refreshSource(url: url)
        }
        isRefreshingAll = false
        refreshInstalledApps(sharedModel: DataManager.shared.model)
    }

    private func refreshSource(url: URL) async {
        refreshInstalledApps(sharedModel: DataManager.shared.model)
        guard let index = sources.firstIndex(where: { $0.url == url }) else {
            return
        }
        sources[index].isLoading = true
        sources[index].error = nil
        do {
            let (source, data) = try await AltStoreSourceLoader.load(from: url)
            guard let sourceIndex = sources.firstIndex(where: { $0.url == url }) else {
                return
            }
            sources[sourceIndex].source = source
            sources[sourceIndex].isLoading = false
            storeCache(data, for: url)
            refreshInstalledApps(sharedModel: DataManager.shared.model)
        } catch {
            if let sourceIndex = sources.firstIndex(where: { $0.url == url }) {
                let isCancelled = (error is CancellationError) || ((error as? URLError)?.code == .cancelled)
                if !(isCancelled && sources[sourceIndex].source != nil) {
                    sources[sourceIndex].error = error.localizedDescription
                }
                sources[sourceIndex].isLoading = false
            }
            refreshInstalledApps(sharedModel: DataManager.shared.model)
        }
    }"""

    target_load_stored = """    private func loadStoredSources() {
        let defaults = UserDefaults.standard
        let stored = defaults.array(forKey: defaultsKey) as? [String] ?? []
        let urls = stored.compactMap { URL(string: $0) }
        self.sources = urls.map { SourceItem(url: $0, isLoading: false) }
        for index in sources.indices {
            let url = sources[index].url
            if let data = cachedData(for: url),
               let cachedSource = try? AltStoreSourceLoader.decode(from: data, baseURL: url) {
                sources[index].source = cachedSource
            }
        }
    }"""

    replacement_load_stored = """    private func loadStoredSources() {
        let stored = LCSourceDefaultSeeder.seedDefaultHomeSourceIfNeeded(
            standardDefaults: UserDefaults.standard,
            appGroupDefaults: LCUtils.appGroupUserDefault
        )
        let urls = stored.compactMap { URL(string: $0) }
        for url in urls {
            expansionStore.ensureDefaultExpanded(for: url)
        }
        self.sources = urls.map { SourceItem(url: $0, isLoading: false) }
        for index in sources.indices {
            let url = sources[index].url
            if let data = cachedData(for: url),
               let cachedSource = try? AltStoreSourceLoader.decode(from: data, baseURL: url) {
                sources[index].source = cachedSource
            }
        }
    }"""

    target_loader_net = """enum AltStoreSourceLoader {
    static func load(from url: URL) async throws -> (AltStoreSource, Data) {
        let (data, response) = try await URLSession.shared.data(from: url)"""

    replacement_loader_net = """enum AltStoreSourceLoader {
    static func load(from url: URL) async throws -> (AltStoreSource, Data) {
        if url.isFileURL {
            let data = try Data(contentsOf: url)
            let source = try decode(from: data, baseURL: url)
            return (source, data)
        }
        let config = URLSessionConfiguration.ephemeral
        config.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        config.urlCache = nil
        config.timeoutIntervalForRequest = 20
        config.timeoutIntervalForResource = 30
        let session = URLSession(configuration: config)
        defer {
            session.finishTasksAndInvalidate()
        }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: 20)
        request.setValue("no-cache, no-store", forHTTPHeaderField: "Cache-Control")
        request.setValue("no-cache", forHTTPHeaderField: "Pragma")
        let (data, response) = try await session.data(for: request)"""

    target_loader = """        let apps = (response.apps ?? []).compactMap { appResponse in
            buildApp(from: appResponse, baseURL: baseURL, fallbackTint: response.tintColor)
        }
        return AltStoreSource(
            name: name,
            identifier: response.identifier,
            subtitle: response.subtitle,
            description: response.description,
            iconURL: url(for: response.iconURL, baseURL: baseURL),
            headerURL: url(for: response.headerURL, baseURL: baseURL),
            tintColor: color(from: response.tintColor),
            website: url(for: response.website, baseURL: baseURL),
            apps: apps
        )
    }
    
    private static func buildApp(from response: AltStoreSourceAppResponse, baseURL: URL, fallbackTint: String?) -> AltStoreSourceApp? {
        guard let name = response.name,
              let bundleIdentifier = response.bundleIdentifier else {
            return nil
        }
        
        let versions = buildVersions(from: response, baseURL: baseURL)
        let latest = versions.first ?? buildLegacyVersion(from: response, baseURL: baseURL)
        
        return AltStoreSourceApp(
            name: name,
            bundleIdentifier: bundleIdentifier,
            developerName: response.developerName,
            subtitle: response.subtitle,
            description: response.localizedDescription ?? response.versionDescription,
            iconURL: url(for: response.iconURL, baseURL: baseURL),
            tintColor: color(from: response.tintColor ?? fallbackTint),
            screenshots: (response.screenshotURLs ?? []).compactMap { url(for: $0, baseURL: baseURL) },
            versions: versions,
            latestVersion: latest,
            isBeta: response.beta ?? false
        )
    }
    
    private static func buildVersions(from response: AltStoreSourceAppResponse, baseURL: URL) -> [AltStoreSourceAppVersion] {
        guard let versions = response.versions else { return [] }
        return versions.compactMap { version in
            guard let versionString = version.version,
                  let downloadURLString = version.downloadURL,
                  let downloadURL = url(for: downloadURLString, baseURL: baseURL) else {
                return nil
            }
            return AltStoreSourceAppVersion(
                version: versionString,
                buildVersion: version.buildVersion,
                releaseDate: parseDate(version.date),
                localizedDescription: version.localizedDescription,
                downloadURL: downloadURL,
                size: version.size
            )
        }
    }
    
    private static func buildLegacyVersion(from response: AltStoreSourceAppResponse, baseURL: URL) -> AltStoreSourceAppVersion? {
        guard let versionString = response.version,
              let downloadURLString = response.downloadURL,
              let downloadURL = url(for: downloadURLString, baseURL: baseURL) else {
            return nil
        }
        return AltStoreSourceAppVersion(
            version: versionString,
            buildVersion: nil,
            releaseDate: parseDate(response.versionDate),
            localizedDescription: response.versionDescription ?? response.localizedDescription,
            downloadURL: downloadURL,
            size: nil
        )
    }"""

    replacement_loader = """        var seenIDs: [String: Int] = [:]
        let apps = (response.apps ?? []).compactMap { appResponse -> AltStoreSourceApp? in
            guard let rawBundleID = appResponse.bundleIdentifier else { return nil }
            let baseID = LCSourceVersionComparator.normalizeBundleIdentifier(rawBundleID)
            let count = (seenIDs[baseID] ?? 0) + 1
            seenIDs[baseID] = count
            let stableID = count == 1 ? baseID : "\\(baseID)#\\(count)"
            return buildApp(from: appResponse, stableID: stableID, baseURL: baseURL, fallbackTint: response.tintColor)
        }
        return AltStoreSource(
            name: name,
            identifier: response.identifier,
            subtitle: response.subtitle,
            description: response.description,
            iconURL: url(for: response.iconURL, baseURL: baseURL),
            headerURL: url(for: response.headerURL, baseURL: baseURL),
            tintColor: color(from: response.tintColor),
            website: url(for: response.website, baseURL: baseURL),
            apps: apps
        )
    }

    private static func buildApp(from response: AltStoreSourceAppResponse, stableID: String, baseURL: URL, fallbackTint: String?) -> AltStoreSourceApp? {
        guard let name = response.name,
              let bundleIdentifier = response.bundleIdentifier else {
            return nil
        }

        let versions = buildVersions(from: response, baseURL: baseURL)
        let latest = versions.first ?? buildLegacyVersion(from: response, baseURL: baseURL)

        return AltStoreSourceApp(
            id: stableID,
            name: name,
            bundleIdentifier: bundleIdentifier,
            developerName: response.developerName,
            subtitle: response.subtitle,
            description: response.localizedDescription ?? response.versionDescription,
            iconURL: url(for: response.iconURL, baseURL: baseURL),
            tintColor: color(from: response.tintColor ?? fallbackTint),
            screenshots: (response.screenshotURLs ?? []).compactMap { url(for: $0, baseURL: baseURL) },
            versions: versions,
            latestVersion: latest,
            isBeta: response.beta ?? false
        )
    }

    private static func buildVersions(from response: AltStoreSourceAppResponse, baseURL: URL) -> [AltStoreSourceAppVersion] {
        guard let versions = response.versions else { return [] }
        return versions.enumerated().compactMap { index, version in
            guard let versionString = version.version,
                  let downloadURLString = version.downloadURL,
                  let downloadURL = url(for: downloadURLString, baseURL: baseURL) else {
                return nil
            }
            let fallbackBuild: String? = (index == 0 && (response.version == nil || response.version == versionString)) ? response.buildVersion : nil
            let resolvedBuild = LCSourceFeedFlexibleValue.resolveBuildVersion(primary: version.buildVersion, secondary: fallbackBuild)
            return AltStoreSourceAppVersion(
                version: versionString,
                buildVersion: resolvedBuild,
                releaseDate: parseDate(version.date),
                localizedDescription: version.localizedDescription,
                downloadURL: downloadURL,
                size: version.size
            )
        }
    }

    private static func buildLegacyVersion(from response: AltStoreSourceAppResponse, baseURL: URL) -> AltStoreSourceAppVersion? {
        guard let versionString = response.version,
              let downloadURLString = response.downloadURL,
              let downloadURL = url(for: downloadURLString, baseURL: baseURL) else {
            return nil
        }
        return AltStoreSourceAppVersion(
            version: versionString,
            buildVersion: response.buildVersion,
            releaseDate: parseDate(response.versionDate),
            localizedDescription: response.versionDescription ?? response.localizedDescription,
            downloadURL: downloadURL,
            size: nil
        )
    }"""

    target_view = """struct LCSourcesView: View {
    @StateObject private var viewModel = AltStoreSourcesViewModel()
    @State private var errorMessage: String?
    @State private var sourcePendingRemoval: AltStoreSourcesViewModel.SourceItem?
    @ObservedObject public var searchContext: SearchContext = SearchContext()
    @State private var expandedSources: Set<URL> = []
    @State private var isManagingSources = false
    
    @EnvironmentObject private var sharedModel : SharedModel
    
    @State private var isViewAppeared = false
    
    var body: some View {
        NavigationView {
            Group {
                if viewModel.sources.isEmpty {
                    VStack(spacing: 12) {
                        Image(systemName: "link.badge.plus")
                            .font(.system(size: 48))
                            .foregroundColor(.secondary)
                        Text("lc.sources.empty".loc)
                            .multilineTextAlignment(.center)
                            .foregroundStyle(.secondary)
                    }
                    .padding()
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                } else {
                    ScrollView {
                        LazyVStack(spacing: 16) {
                            ForEach(viewModel.sources, id: \\.id) { item in
                                let apps = filteredApps(for: item)
                                AltStoreSourceSectionView(
                                    item: item,
                                    filteredApps: apps,
                                    isFiltering: isFiltering,
                                    isExpanded: expandedSources.contains(item.id),
                                    onRefresh: { Task { await viewModel.refreshSource(item) } },
                                    onInstall: install(app:),
                                    onRemove: { sourcePendingRemoval = item },
                                    toggleExpanded: { toggleExpansion(for: item.id) }
                                )
                                .padding(.horizontal)
                                .animation(.easeInOut, value: apps.count)
                            }
                            
                            if totalFilteredAppCount == 0 {
                                VStack(spacing: 8) {
                                    Text("lc.sources.section.noApps".loc)
                                        .foregroundStyle(.gray)
                                        .multilineTextAlignment(.center)
                                }
                                .frame(maxWidth: .infinity)
                                .frame(minHeight: 160, alignment: .center)
                                .padding(.horizontal)
                            }
                        }
                        .padding(.vertical)
                    }
                }
            }
            .navigationTitle("lc.tabView.sources".loc)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    if viewModel.isRefreshingAll {
                        ProgressView()
                    } else {
                        Button("lc.sources.refreshAll".loc, systemImage: "arrow.clockwise") {
                            Task { await viewModel.refreshAllSources() }
                        }
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("lc.sources.addSource".loc, systemImage: "plus") {
                        isManagingSources = true
                    }
                }
            }"""

    replacement_view = """fileprivate enum LCSourceBatchActionMode: Equatable {
    case installAll
    case updateAll
}

struct LCSourcesView: View {
    typealias BatchActionMode = LCSourceBatchActionMode

    @StateObject private var viewModel = AltStoreSourcesViewModel()
    @State private var errorMessage: String?
    @State private var sourcePendingRemoval: AltStoreSourcesViewModel.SourceItem?
    @ObservedObject public var searchContext: SearchContext = SearchContext()
    @State private var isManagingSources = false
    @State private var installingBundleID: String?
    @State private var installProgressVisible = false
    @State private var installProgressPercentage: Float = 0.0
    @State private var installObserver: NSKeyValueObservation?
    @State private var activeBatchMode: BatchActionMode?
    @State private var batchCurrentIndex = 0
    @State private var batchTotalCount = 0
    @State private var batchCurrentAppName = ""
    @State private var batchResultMessage: String?

    @EnvironmentObject private var sharedModel: SharedModel
    @EnvironmentObject private var downloadHelper: DownloadHelper

    @State private var isViewAppeared = false

    private var isBusyInstalling: Bool {
        activeBatchMode != nil || installingBundleID != nil || sharedModel.isInstallingApp
    }

    var body: some View {
        NavigationView {
            ScrollView {
                Group {
                    if viewModel.sources.isEmpty {
                        VStack(spacing: 14) {
                            Image(systemName: "link.badge.plus")
                                .font(.system(size: 48))
                                .foregroundColor(.secondary)
                            Text("lc.sources.empty".loc)
                                .multilineTextAlignment(.center)
                                .foregroundStyle(.secondary)
                            Button {
                                isManagingSources = true
                            } label: {
                                Label("lc.sources.addSource".loc, systemImage: "plus")
                                    .font(.subheadline.weight(.semibold))
                                    .padding(.horizontal, 16)
                                    .padding(.vertical, 8)
                            }
                            .buttonStyle(.borderedProminent)
                            .clipShape(Capsule())
                        }
                        .padding()
                        .frame(maxWidth: .infinity, minHeight: 360, alignment: .center)
                    } else {
                        LazyVStack(spacing: 16) {
                            let updatableItems = viewModel.updatableApps()
                            let installableItems = viewModel.installableApps()
                            if sharedModel.multiLCStatus != 2
                                && (activeBatchMode != nil || !updatableItems.isEmpty || !installableItems.isEmpty || batchResultMessage != nil) {
                                LCSourceBatchActionHeaderBar(
                                    updatableCount: updatableItems.count,
                                    installableCount: installableItems.count,
                                    activeMode: activeBatchMode,
                                    currentIndex: batchCurrentIndex,
                                    totalCount: batchTotalCount,
                                    currentAppName: batchCurrentAppName,
                                    resultMessage: batchResultMessage,
                                    isBusy: isBusyInstalling,
                                    onInstallAll: {
                                        Task { await performBatchAction(apps: installableItems, mode: .installAll) }
                                    },
                                    onUpdateAll: {
                                        Task { await performBatchAction(apps: updatableItems, mode: .updateAll) }
                                    }
                                )
                                .padding(.horizontal)
                            }

                            ForEach(viewModel.sources, id: \\.id) { item in
                                let apps = filteredApps(for: item)
                                let sectionUpdatable = viewModel.updatableApps(in: item)
                                let sectionInstallable = viewModel.installableApps(in: item)
                                AltStoreSourceSectionView(
                                    item: item,
                                    filteredApps: apps,
                                    isFiltering: isFiltering,
                                    isExpanded: viewModel.isSourceExpanded(item.url),
                                    canBatchManage: sharedModel.multiLCStatus != 2,
                                    isBusy: isBusyInstalling,
                                    sourceUpdatableApps: sectionUpdatable,
                                    sourceInstallableApps: sectionInstallable,
                                    installStateProvider: { viewModel.installState(for: $0) },
                                    installingBundleID: installingBundleID,
                                    onInstallAllInSource: {
                                        Task { await performBatchAction(apps: sectionInstallable, mode: .installAll) }
                                    },
                                    onUpdateAllInSource: {
                                        Task { await performBatchAction(apps: sectionUpdatable, mode: .updateAll) }
                                    },
                                    onAddSource: { isManagingSources = true },
                                    onRefresh: {
                                        Task { await Task { @MainActor in await viewModel.refreshSource(item) }.value }
                                    },
                                    onInstall: handleAppAction(app:),
                                    onRemove: { sourcePendingRemoval = item },
                                    toggleExpanded: { toggleExpansion(for: item.url) }
                                )
                                .padding(.horizontal)
                                .animation(.easeInOut, value: apps.count)
                            }

                            if totalFilteredAppCount == 0 {
                                VStack(spacing: 8) {
                                    Text("lc.sources.section.noApps".loc)
                                        .foregroundStyle(.gray)
                                        .multilineTextAlignment(.center)
                                }
                                .frame(maxWidth: .infinity)
                                .frame(minHeight: 160, alignment: .center)
                                .padding(.horizontal)
                            }
                        }
                        .padding(.vertical)
                    }
                }
                .background(
                    LCScrollViewPullRefreshSupport {
                        await Task { @MainActor in
                            await viewModel.refreshAllSources()
                        }.value
                    }
                )
            }
            .refreshable {
                await Task { @MainActor in
                    await viewModel.refreshAllSources()
                }.value
            }
            .navigationBarProgressBar(show: $installProgressVisible, progress: $installProgressPercentage)
            .navigationTitle("lc.tabView.sources".loc)"""

    target_lifecycle = """        .onAppear {
            if sharedModel.selectedTab == .sources {
                viewModel.loadSourcesIfNeeded()
            }
            expandedSources = []
            if !isViewAppeared {
                guard sharedModel.selectedTab == .sources, let link = sharedModel.deepLink else { return }
                sharedModel.deepLink = nil
                handleURL(url: link)
                isViewAppeared = true
            }
        }
        .onChange(of: sharedModel.selectedTab) { tab in
            if tab == .sources {
                viewModel.loadSourcesIfNeeded()
            }
        }
        .onChange(of: viewModel.sources) { newSources in
            let newSet = Set(newSources.map { $0.id })
            expandedSources = expandedSources.intersection(newSet)
        }
        .onChange(of: sharedModel.deepLink) { link in
            guard sharedModel.selectedTab == .sources, let link else { return }
            sharedModel.deepLink = nil
            handleURL(url: link)
        }"""

    replacement_lifecycle = """        .onAppear {
            viewModel.refreshInstalledApps(sharedModel: sharedModel)
            if sharedModel.selectedTab == .sources {
                viewModel.loadSourcesIfNeeded()
            }
            if !isViewAppeared {
                guard sharedModel.selectedTab == .sources, let link = sharedModel.deepLink else { return }
                sharedModel.deepLink = nil
                handleURL(url: link)
                isViewAppeared = true
            }
        }
        .onForeground {
            viewModel.refreshInstalledApps(sharedModel: sharedModel)
        }
        .onChange(of: sharedModel.selectedTab) { tab in
            if tab == .sources {
                viewModel.loadSourcesIfNeeded()
            }
        }
        .onChange(of: sharedModel.apps) { _ in
            viewModel.refreshInstalledApps(sharedModel: sharedModel)
        }
        .onChange(of: sharedModel.hiddenApps) { _ in
            viewModel.refreshInstalledApps(sharedModel: sharedModel)
        }
        .onChange(of: sharedModel.deepLink) { link in
            guard sharedModel.selectedTab == .sources, let link else { return }
            sharedModel.deepLink = nil
            handleURL(url: link)
        }"""

    target_actions = """    @MainActor
    private func install(app: AltStoreSourceApp) {
        guard let downloadURL = app.latestVersion?.downloadURL else {
            errorMessage = "lc.sources.error.missingDownload".loc
            return
        }
        withAnimation {
            DataManager.shared.model.selectedTab = .apps
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            NotificationCenter.default.post(name: NSNotification.InstallAppNotification, object: ["url": downloadURL])
        }


    }
    
    private func toggleExpansion(for id: URL) {
        withAnimation(.easeInOut) {
            if expandedSources.contains(id) {
                expandedSources.remove(id)
            } else {
                expandedSources.insert(id)
            }
        }
    }"""

    replacement_actions = """    @MainActor
    private func handleAppAction(app: AltStoreSourceApp) {
        switch viewModel.installState(for: app) {
        case .installed:
            return
        case .notInstalled, .updateAvailable:
            break
        }
        guard !isBusyInstalling else {
            errorMessage = "lc.sources.installInProgress".loc
            return
        }
        guard app.latestVersion?.downloadURL != nil else {
            errorMessage = "lc.sources.error.missingDownload".loc
            return
        }
        Task { await performSourceInstall(app: app, silentOverwrite: true) }
    }

    @MainActor
    private func preflightContainerNotRunning(for bundleIdentifier: String) -> String? {
        let targetKey = LCSourceVersionComparator.normalizeBundleIdentifier(bundleIdentifier)
        guard let existing = (sharedModel.apps + sharedModel.hiddenApps).first(where: {
            !$0.isBuiltInSideStore && LCSourceVersionComparator.normalizeBundleIdentifier($0.appInfo.bundleIdentifier()) == targetKey
        }) else {
            return nil
        }
        if existing.isAppRunning {
            return "lc.container.inUse".loc
        }
        if #available(iOS 16.0, *) {
            for folderName in existing.ownedDataFolderNames() {
                if MultitaskManager.isUsing(container: folderName) {
                    return "lc.container.inUse".loc
                }
            }
        }
        for container in existing.appInfo.containers {
            if container.storageBookMark != nil || container.folderName.isEmpty {
                continue
            }
            if let runningLC = LCSharedUtils.getContainerUsingLCScheme(withFolderName: container.folderName) {
                return String.localizedStringWithFormat("lc.appSettings.appOpenInOtherLc %@ %@".loc, runningLC, runningLC)
            }
        }
        return nil
    }

    @MainActor
    private func performSourceInstall(app: AltStoreSourceApp, silentOverwrite: Bool) async {
        guard sharedModel.multiLCStatus != 2 else {
            errorMessage = "lc.appList.manageInPrimaryTip".loc
            return
        }
        guard !isBusyInstalling else {
            errorMessage = "lc.sources.installInProgress".loc
            return
        }
        guard let downloadURL = app.latestVersion?.downloadURL else {
            errorMessage = "lc.sources.error.missingDownload".loc
            return
        }

        if let busyReason = preflightContainerNotRunning(for: app.bundleIdentifier) {
            errorMessage = busyReason
            return
        }

        _ = LCSideStoreCertAutoSync.syncIfNeeded()
        batchResultMessage = nil
        let targetKey = LCSourceVersionComparator.normalizeBundleIdentifier(app.bundleIdentifier)
        sharedModel.isInstallingApp = true
        installingBundleID = targetKey
        installProgressVisible = true
        installProgressPercentage = 0.0
        defer {
            sharedModel.isInstallingApp = false
            installingBundleID = nil
            installProgressVisible = false
            installObserver = nil
            viewModel.refreshInstalledApps(sharedModel: sharedModel)
        }

        let fm = FileManager.default
        let tempIpaURL = fm.temporaryDirectory.appendingPathComponent("LCSource-\\(UUID().uuidString).ipa")
        defer {
            try? fm.removeItem(at: tempIpaURL)
        }

        do {
            let sourceFileURL: URL
            if downloadURL.isFileURL {
                sourceFileURL = downloadURL
                installProgressPercentage = 0.55
            } else {
                try await LCSourceDirectDownloader.download(from: downloadURL, to: tempIpaURL) { dlProgress in
                    DispatchQueue.main.async {
                        self.installProgressPercentage = dlProgress * 0.55
                    }
                }
                sourceFileURL = tempIpaURL
            }

            let installProgress = Progress.discreteProgress(totalUnitCount: 100)
            installObserver = installProgress.observe(\\.fractionCompleted) { p, _ in
                DispatchQueue.main.async {
                    self.installProgressPercentage = 0.55 + Float(p.fractionCompleted) * 0.45
                }
            }
            if let nonFatalSignWarning = try await LCSourceAppInstaller.installIpa(
                at: sourceFileURL,
                sharedModel: sharedModel,
                progress: installProgress,
                silentOverwrite: silentOverwrite
            ) {
                errorMessage = nonFatalSignWarning
            }
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    @MainActor
    private func performBatchAction(apps: [AltStoreSourceApp], mode: BatchActionMode) async {
        guard sharedModel.multiLCStatus != 2 else {
            errorMessage = "lc.appList.manageInPrimaryTip".loc
            return
        }
        guard !apps.isEmpty else {
            return
        }
        guard !isBusyInstalling else {
            errorMessage = "lc.sources.installInProgress".loc
            return
        }

        _ = LCSideStoreCertAutoSync.syncIfNeeded()
        activeBatchMode = mode
        batchResultMessage = nil
        batchTotalCount = apps.count
        batchCurrentIndex = 0
        batchCurrentAppName = ""
        sharedModel.isInstallingApp = true
        installProgressVisible = true
        installProgressPercentage = 0.0

        var succeededCount = 0
        var failureMessages: [String] = []
        let fm = FileManager.default
        let total = Float(max(apps.count, 1))

        for (index, app) in apps.enumerated() {
            batchCurrentIndex = index + 1
            batchCurrentAppName = app.name
            let targetKey = LCSourceVersionComparator.normalizeBundleIdentifier(app.bundleIdentifier)
            installingBundleID = targetKey
            let baseFraction = Float(index) / total
            installProgressPercentage = baseFraction

            guard let downloadURL = app.latestVersion?.downloadURL else {
                installingBundleID = nil
                failureMessages.append("\\(app.name): \\("lc.sources.error.missingDownload".loc)")
                continue
            }
            if let busyReason = preflightContainerNotRunning(for: app.bundleIdentifier) {
                installingBundleID = nil
                failureMessages.append("\\(app.name): \\(busyReason)")
                continue
            }

            let tempIpaURL = fm.temporaryDirectory.appendingPathComponent("LCBatch-\\(UUID().uuidString).ipa")
            do {
                let sourceFileURL: URL
                if downloadURL.isFileURL {
                    sourceFileURL = downloadURL
                    installProgressPercentage = baseFraction + (0.55 / total)
                } else {
                    try await LCSourceDirectDownloader.download(from: downloadURL, to: tempIpaURL) { dlProgress in
                        DispatchQueue.main.async {
                            self.installProgressPercentage = baseFraction + (dlProgress * 0.55) / total
                        }
                    }
                    sourceFileURL = tempIpaURL
                }

                let installProgress = Progress.discreteProgress(totalUnitCount: 100)
                installObserver = installProgress.observe(\\.fractionCompleted) { p, _ in
                    DispatchQueue.main.async {
                        self.installProgressPercentage = baseFraction + (0.55 + Float(p.fractionCompleted) * 0.45) / total
                    }
                }
                _ = try await LCSourceAppInstaller.installIpa(
                    at: sourceFileURL,
                    sharedModel: sharedModel,
                    progress: installProgress,
                    silentOverwrite: true
                )
                installObserver = nil
                installingBundleID = nil
                try? fm.removeItem(at: tempIpaURL)
                succeededCount += 1
                viewModel.refreshInstalledApps(sharedModel: sharedModel)
            } catch {
                installObserver = nil
                installingBundleID = nil
                try? fm.removeItem(at: tempIpaURL)
                failureMessages.append("\\(app.name): \\(error.localizedDescription)")
                viewModel.refreshInstalledApps(sharedModel: sharedModel)
            }
        }

        installProgressPercentage = 1.0
        installingBundleID = nil
        installObserver = nil
        activeBatchMode = nil
        sharedModel.isInstallingApp = false
        installProgressVisible = false
        viewModel.refreshInstalledApps(sharedModel: sharedModel)

        if failureMessages.isEmpty {
            let doneKey = (mode == .installAll)
                ? "lc.sources.batchInstall.completed %lld"
                : "lc.sources.batchUpdate.completed %lld"
            let doneMsg = String.localizedStringWithFormat(doneKey.loc, Int64(succeededCount))
            withAnimation(.easeInOut(duration: 0.2)) {
                batchResultMessage = doneMsg
            }
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 2_500_000_000)
                if batchResultMessage == doneMsg {
                    withAnimation(.easeInOut(duration: 0.2)) {
                        batchResultMessage = nil
                    }
                }
            }
        } else {
            let partialKey = (mode == .installAll)
                ? "lc.sources.batchInstall.partial %lld %lld"
                : "lc.sources.batchUpdate.partial %lld %lld"
            let partialMsg = String.localizedStringWithFormat(
                partialKey.loc,
                Int64(succeededCount),
                Int64(failureMessages.count)
            )
            withAnimation(.easeInOut(duration: 0.2)) {
                batchResultMessage = partialMsg
            }
            errorMessage = failureMessages.prefix(3).joined(separator: "\\n")
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 3_500_000_000)
                if batchResultMessage == partialMsg {
                    withAnimation(.easeInOut(duration: 0.2)) {
                        batchResultMessage = nil
                    }
                }
            }
        }
    }

    private func toggleExpansion(for url: URL) {
        withAnimation(.easeInOut(duration: 0.2)) {
            viewModel.toggleExpansion(for: url)
        }
    }"""

    target_manage_sheet = """            List {
                Section {
                    if viewModel.sources.isEmpty {
                        Text("lc.sources.empty".loc)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(viewModel.sources, id: \\.id) { item in
                            HStack(alignment: .top, spacing: 12) {
                                SourceIconView(url: resolvedIconURL(for: item))
                                    .frame(width: 36, height: 36)
                                    .clipShape(RoundedRectangle(cornerRadius: 8))
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(item.displayName)
                                        .bold()
                                    Text(item.url.absoluteString)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                        .textSelection(.enabled)
                                }
                            }
                            .swipeActions(edge: .trailing) {
                                Button(role: .destructive) {
                                    sourcePendingRemoval = item
                                } label: {
                                    Label("lc.sources.removeSource".loc, systemImage: "trash")
                                }
                            }
                        }
                    }
                } header: {
                    Text("lc.sources.manage.current".loc)
                }
                
                Section {
                    VStack(alignment: .leading, spacing: 12) {
                        TextField("https://example.com/source.json", text: $manualSourceValue)
                            .textContentType(.URL)
                            .keyboardType(.URL)
                            .autocapitalization(.none)
                            .disableAutocorrection(true)
                            .focused($isManualFieldFocused)
                        
                        Button {
                            attemptManualAdd()
                        } label: {
                            if isAddingManual {
                                ProgressView()
                                    .frame(maxWidth: .infinity)
                            } else {
                                Text("lc.sources.addSource".loc)
                                    .frame(maxWidth: .infinity)
                            }
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(manualSourceValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isAddingManual)
                    }
                    .padding(.vertical, 4)
                } header: {
                    Text("lc.sources.manage.manual".loc)
                }
            }"""

    replacement_manage_sheet = """            List {
                Section {
                    VStack(alignment: .leading, spacing: 12) {
                        TextField("https://example.com/source.json", text: $manualSourceValue)
                            .textContentType(.URL)
                            .keyboardType(.URL)
                            .autocapitalization(.none)
                            .disableAutocorrection(true)
                            .focused($isManualFieldFocused)

                        Button {
                            attemptManualAdd()
                        } label: {
                            if isAddingManual {
                                ProgressView()
                                    .frame(maxWidth: .infinity)
                            } else {
                                Text("lc.sources.addSource".loc)
                                    .frame(maxWidth: .infinity)
                            }
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(manualSourceValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || isAddingManual)
                    }
                    .padding(.vertical, 4)
                } header: {
                    Text("lc.sources.manage.manual".loc)
                }

                Section {
                    if viewModel.sources.isEmpty {
                        Text("lc.sources.empty".loc)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(viewModel.sources, id: \\.id) { item in
                            HStack(alignment: .top, spacing: 12) {
                                SourceIconView(url: resolvedIconURL(for: item))
                                    .frame(width: 36, height: 36)
                                    .clipShape(RoundedRectangle(cornerRadius: 8))
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(item.displayName)
                                        .bold()
                                    Text(item.url.absoluteString)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                        .textSelection(.enabled)
                                }
                            }
                            .swipeActions(edge: .trailing) {
                                Button(role: .destructive) {
                                    sourcePendingRemoval = item
                                } label: {
                                    Label("lc.sources.removeSource".loc, systemImage: "trash")
                                }
                            }
                        }
                    }
                } header: {
                    Text("lc.sources.manage.current".loc)
                }
            }
            .onAppear {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
                    isManualFieldFocused = true
                }
            }"""

    target_attempt_add = """            if success {
                manualSourceValue = ""
                isManualFieldFocused = false
            }"""
    replacement_attempt_add = """            if success {
                manualSourceValue = ""
                isManualFieldFocused = false
                isPresented = false
            }"""

    target_section_and_banner = """private struct AltStoreSourceSectionView: View {
    let item: AltStoreSourcesViewModel.SourceItem
    let filteredApps: [AltStoreSourceApp]
    let isFiltering: Bool
    let isExpanded: Bool
    let onRefresh: () -> Void
    let onInstall: (AltStoreSourceApp) -> Void
    let onRemove: () -> Void
    let toggleExpanded: () -> Void
    
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .center, spacing: 12) {
                Button(action: toggleExpanded) {
                    HStack(spacing: 10) {
                        Image(systemName: isExpanded ? "chevron.down" : "chevron.right")
                            .foregroundStyle(.secondary)
                        SourceIconView(url: item.primaryIconURL)
                            .frame(width: 36, height: 36)
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                        Text(item.source?.name ?? item.displayName)
                            .font(.system(.title2).bold())
                    }
                }
                .buttonStyle(.plain)
                Spacer()
                if item.isLoading {
                    ProgressView()
                } else {
                    Menu {
                        Button("lc.sources.refresh".loc, systemImage: "arrow.clockwise", action: onRefresh)
                        Button("lc.sources.removeSource".loc, systemImage: "trash", role: .destructive, action: onRemove)
                    } label: {
                        Image(systemName: "ellipsis.circle")
                            .imageScale(.large)
                            .foregroundColor(.secondary)
                    }
                }
            }
            
            if let subtitle = item.source?.subtitle, !subtitle.isEmpty {
                Text(subtitle)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else if item.source == nil, let host = item.url.host {
                Text(host)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            
            if let error = item.error {
                VStack(alignment: .leading, spacing: 6) {
                    Text("lc.sources.section.error".loc)
                        .font(.subheadline)
                        .bold()
                    Text(error)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                    Button("lc.sources.refresh".loc, action: onRefresh)
                        .font(.footnote)
                }
                .padding()
                .background(
                    RoundedRectangle(cornerRadius: 18)
                        .fill(Color(uiColor: UIColor.secondarySystemBackground))
                )
            } else if let source = item.source, isExpanded || isFiltering {
                VStack(spacing: 12) {
                    ForEach(filteredApps[0..<min(50, filteredApps.count)]) { app in
                        LCSourceAppBanner(app: app, source: source, installAction: onInstall)
                    }
                    if filteredApps.isEmpty {
                        if source.apps.isEmpty || isFiltering {
                            Text("lc.sources.section.noApps".loc)
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    } else if filteredApps.count > 50 {
                        Text("lc.sources.section.tooManyApps".loc)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            } else if item.isLoading {
                ProgressView("lc.sources.loading".loc)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

private struct LCSourceAppBanner: View {
    let app: AltStoreSourceApp
    let source: AltStoreSource
    let installAction: (AltStoreSourceApp) -> Void
    
    @AppStorage("dynamicColors") private var dynamicColors = true
    @Environment(\\.colorScheme) var colorScheme
    
    private var primaryColor: Color {
        guard dynamicColors else { return Color("FontColor") }
        return app.tintColor ?? source.tintColor ?? Color("FontColor")
    }
    
    private var textColor: Color {
        _ = colorScheme == .dark // trigger refresh
        let color = dynamicColors ? primaryColor : Color("FontColor")
        return color.readableTextColor()
    }
    
    private var backgroundColor: Color {
        dynamicColors ? primaryColor.opacity(0.5) : Color("AppBannerBG")
    }
    
    private var metadataText: String {
        guard let latest = app.latestVersion else {
            return app.bundleIdentifier
        }
        if let build = latest.buildVersion, !build.isEmpty {
            return "\\(latest.version) (\\(build)) • \\(app.bundleIdentifier)"
        }
        return "\\(latest.version) • \\(app.bundleIdentifier)"
    }
    
    private var subtitleText: String {
        if let subtitle = app.subtitle, !subtitle.isEmpty {
            return subtitle
        }
        if let developer = app.developerName, !developer.isEmpty {
            return developer
        }
        return ""
    }
    
    var body: some View {
        HStack {
            HStack(alignment: .center, spacing: 12) {
                SourceIconView(url: app.iconURL)
                    .frame(width: 60, height: 60)
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 6) {
                        Text(app.name)
                            .font(.system(size: 16)).bold()
                        if app.isBeta {
                            Text("lc.sources.badge.beta".loc.uppercased())
                                .font(.system(size: 9, weight: .heavy))
                                .foregroundColor(.white)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 3)
                                .background(Capsule().fill(Color.orange))
                        }
                    }
                    Text(metadataText)
                        .font(.system(size: 12))
                        .foregroundColor(textColor)
                        .lineLimit(1)
                    if !subtitleText.isEmpty {
                        Text(subtitleText)
                            .font(.system(size: 11))
                            .foregroundColor(textColor)
                            .lineLimit(1)
                    }
                }
            }
            .allowsHitTesting(false)
            Spacer()
            Button {
                installAction(app)
            } label: {
                Text("lc.common.install".loc)
                    .bold()
                    .foregroundColor(.white)
                    .lineLimit(1)
                    .frame(height: 32)
                    .minimumScaleFactor(0.1)
            }
            .buttonStyle(BasicButtonStyle())
            .padding()
            .frame(idealWidth: 70)
            .frame(height: 32)
            .fixedSize()
            .background(
                Capsule().fill(dynamicColors ? primaryColor : Color("FontColor"))
            )
            .clipShape(Capsule())
        }
        .padding()
        .frame(height: 88)
        .background {
            RoundedRectangle(cornerSize: CGSize(width: 22, height: 22))
                .fill(backgroundColor)
        }
    }
}"""

    replacement_section_and_banner = """private struct LCSourceBatchActionHeaderBar: View {
    let updatableCount: Int
    let installableCount: Int
    let activeMode: LCSourceBatchActionMode?
    let currentIndex: Int
    let totalCount: Int
    let currentAppName: String
    let resultMessage: String?
    let isBusy: Bool
    let onInstallAll: () -> Void
    let onUpdateAll: () -> Void

    private let accentFill = Color(red: 0x00 / 255.0, green: 0xDC / 255.0, blue: 0x82 / 255.0)
    private let accentInk = Color(red: 0x04 / 255.0, green: 0x12 / 255.0, blue: 0x0B / 255.0)
    private let secondaryFill = Color(red: 0x1C / 255.0, green: 0x26 / 255.0, blue: 0x21 / 255.0)
    private let secondaryText = Color(red: 0xD5 / 255.0, green: 0xE6 / 255.0, blue: 0xDD / 255.0)

    var body: some View {
        HStack(spacing: 10) {
            if let activeMode {
                ProgressView()
                    .tint(accentFill)
                let progressKey = (activeMode == .installAll)
                    ? "lc.sources.batchInstall.progress %lld %lld %@"
                    : "lc.sources.batchUpdate.progress %lld %lld %@"
                Text(
                    String.localizedStringWithFormat(
                        progressKey.loc,
                        Int64(currentIndex),
                        Int64(max(totalCount, 1)),
                        currentAppName
                    )
                )
                .font(.subheadline.weight(.semibold))
                .lineLimit(1)
                Spacer(minLength: 0)
            } else if let resultMessage {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundColor(accentFill)
                Text(resultMessage)
                    .font(.subheadline.weight(.medium))
                    .lineLimit(1)
                Spacer(minLength: 0)
            } else if updatableCount > 0 {
                Image(systemName: "arrow.triangle.2.circlepath.circle.fill")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundColor(accentFill)
                Text(
                    String.localizedStringWithFormat(
                        "lc.sources.batchUpdate.availableCount %lld".loc,
                        Int64(updatableCount)
                    )
                )
                .font(.subheadline.weight(.semibold))
                .lineLimit(1)
                .minimumScaleFactor(0.85)
                Spacer(minLength: 6)
                if installableCount > 0 {
                    Button(action: onInstallAll) {
                        Text("lc.sources.batchInstall.action".loc)
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundColor(secondaryText)
                            .padding(.horizontal, 12)
                            .frame(minHeight: 32)
                    }
                    .buttonStyle(BasicButtonStyle())
                    .disabled(isBusy)
                    .fixedSize(horizontal: true, vertical: false)
                    .background(Capsule().fill(secondaryFill))
                    .overlay(Capsule().strokeBorder(Color.white.opacity(0.16), lineWidth: 0.8))
                    .clipShape(Capsule())
                }
                Button(action: onUpdateAll) {
                    Text("lc.sources.batchUpdate.action".loc)
                        .font(.system(size: 14, weight: .bold))
                        .foregroundColor(accentInk)
                        .padding(.horizontal, 14)
                        .frame(minHeight: 32)
                }
                .buttonStyle(BasicButtonStyle())
                .disabled(isBusy)
                .fixedSize(horizontal: true, vertical: false)
                .background(Capsule().fill(accentFill))
                .clipShape(Capsule())
            } else if installableCount > 0 {
                Image(systemName: "arrow.down.circle.fill")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundColor(accentFill)
                Text(
                    String.localizedStringWithFormat(
                        "lc.sources.batchInstall.availableCount %lld".loc,
                        Int64(installableCount)
                    )
                )
                .font(.subheadline.weight(.semibold))
                .lineLimit(1)
                .minimumScaleFactor(0.85)
                Spacer(minLength: 8)
                Button(action: onInstallAll) {
                    Text("lc.sources.batchInstall.action".loc)
                        .font(.system(size: 14, weight: .bold))
                        .foregroundColor(accentInk)
                        .padding(.horizontal, 14)
                        .frame(minHeight: 32)
                }
                .buttonStyle(BasicButtonStyle())
                .disabled(isBusy)
                .fixedSize(horizontal: true, vertical: false)
                .background(Capsule().fill(accentFill))
                .clipShape(Capsule())
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(
            RoundedRectangle(cornerRadius: 16)
                .fill(Color(uiColor: UIColor.secondarySystemBackground))
        )
    }
}

private enum LCSourceDirectDownloader {
    private final class Delegate: NSObject, URLSessionDownloadDelegate {
        private let destinationURL: URL
        private let onProgress: (Float) -> Void
        private let onComplete: (Result<Void, Error>) -> Void
        private var completed = false

        init(
            destinationURL: URL,
            onProgress: @escaping (Float) -> Void,
            onComplete: @escaping (Result<Void, Error>) -> Void
        ) {
            self.destinationURL = destinationURL
            self.onProgress = onProgress
            self.onComplete = onComplete
        }

        private func finish(_ result: Result<Void, Error>, session: URLSession) {
            guard !completed else { return }
            completed = true
            session.finishTasksAndInvalidate()
            onComplete(result)
        }

        func urlSession(
            _ session: URLSession,
            downloadTask: URLSessionDownloadTask,
            didWriteData bytesWritten: Int64,
            totalBytesWritten: Int64,
            totalBytesExpectedToWrite: Int64
        ) {
            guard totalBytesExpectedToWrite > 0 else { return }
            let fraction = min(max(Float(totalBytesWritten) / Float(totalBytesExpectedToWrite), 0.0), 1.0)
            onProgress(fraction)
        }

        func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
            if let http = downloadTask.response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
                let err = NSError(
                    domain: "LCSourceDownload",
                    code: http.statusCode,
                    userInfo: [NSLocalizedDescriptionKey: "HTTP \\(http.statusCode)"]
                )
                finish(.failure(err), session: session)
                return
            }
            do {
                let fm = FileManager.default
                if fm.fileExists(atPath: destinationURL.path) {
                    try fm.removeItem(at: destinationURL)
                }
                try fm.moveItem(at: location, to: destinationURL)
                onProgress(1.0)
                finish(.success(()), session: session)
            } catch {
                finish(.failure(error), session: session)
            }
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
            if let error {
                finish(.failure(error), session: session)
            } else if !completed {
                finish(.failure(URLError(.badServerResponse)), session: session)
            }
        }
    }

    static func download(from url: URL, to destinationURL: URL, onProgress: @escaping (Float) -> Void) async throws {
        try await withUnsafeThrowingContinuation { (continuation: UnsafeContinuation<Void, Error>) in
            let config = URLSessionConfiguration.ephemeral
            config.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
            config.urlCache = nil
            config.timeoutIntervalForRequest = 60
            config.timeoutIntervalForResource = 300
            let delegate = Delegate(
                destinationURL: destinationURL,
                onProgress: onProgress,
                onComplete: { result in
                    continuation.resume(with: result)
                }
            )
            let session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
            var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: 60)
            request.setValue("no-cache, no-store", forHTTPHeaderField: "Cache-Control")
            request.setValue("no-cache", forHTTPHeaderField: "Pragma")
            session.downloadTask(with: request).resume()
        }
    }
}

private struct AltStoreSourceSectionView: View {
    let item: AltStoreSourcesViewModel.SourceItem
    let filteredApps: [AltStoreSourceApp]
    let isFiltering: Bool
    let isExpanded: Bool
    let canBatchManage: Bool
    let isBusy: Bool
    let sourceUpdatableApps: [AltStoreSourceApp]
    let sourceInstallableApps: [AltStoreSourceApp]
    let installStateProvider: (AltStoreSourceApp) -> LCSourceInstallState
    let installingBundleID: String?
    let onInstallAllInSource: () -> Void
    let onUpdateAllInSource: () -> Void
    let onAddSource: () -> Void
    let onRefresh: () -> Void
    let onInstall: (AltStoreSourceApp) -> Void
    let onRemove: () -> Void
    let toggleExpanded: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .center, spacing: 12) {
                Button(action: toggleExpanded) {
                    HStack(spacing: 10) {
                        Image(systemName: isExpanded ? "chevron.down" : "chevron.right")
                            .foregroundStyle(.secondary)
                        SourceIconView(url: item.primaryIconURL)
                            .frame(width: 36, height: 36)
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                        Text(item.source?.name ?? item.displayName)
                            .font(.system(.title2).bold())
                    }
                }
                .buttonStyle(.plain)
                Spacer()
                HStack(spacing: 8) {
                    if item.isLoading {
                        ProgressView()
                            .scaleEffect(0.85)
                    }
                    Menu {
                        if canBatchManage {
                            if !sourceUpdatableApps.isEmpty {
                                Button(
                                    "lc.sources.batchUpdate.action".loc,
                                    systemImage: "arrow.triangle.2.circlepath.circle",
                                    action: onUpdateAllInSource
                                )
                                .disabled(isBusy)
                            }
                            if !sourceInstallableApps.isEmpty {
                                Button(
                                    "lc.sources.batchInstall.action".loc,
                                    systemImage: "arrow.down.circle",
                                    action: onInstallAllInSource
                                )
                                .disabled(isBusy)
                            }
                            if !sourceUpdatableApps.isEmpty || !sourceInstallableApps.isEmpty {
                                Divider()
                            }
                        }
                        Button("lc.sources.addSource".loc, systemImage: "plus", action: onAddSource)
                        Button("lc.sources.refresh".loc, systemImage: "arrow.clockwise", action: onRefresh)
                        Button("lc.sources.removeSource".loc, systemImage: "trash", role: .destructive, action: onRemove)
                    } label: {
                        Image(systemName: "ellipsis.circle")
                            .imageScale(.large)
                            .foregroundColor(.secondary)
                    }
                }
            }

            if let subtitle = item.source?.subtitle, !subtitle.isEmpty {
                Text(subtitle)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else if item.source == nil, let host = item.url.host {
                Text(host)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }

            if let error = item.error {
                VStack(alignment: .leading, spacing: 6) {
                    Text("lc.sources.section.error".loc)
                        .font(.subheadline)
                        .bold()
                    Text(error)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                    Button("lc.sources.refresh".loc, action: onRefresh)
                        .font(.footnote)
                }
                .padding()
                .background(
                    RoundedRectangle(cornerRadius: 18)
                        .fill(Color(uiColor: UIColor.secondarySystemBackground))
                )
            }

            if let source = item.source, isExpanded || isFiltering {
                VStack(spacing: 12) {
                    ForEach(Array(filteredApps.prefix(50))) { app in
                        let normalizedID = LCSourceVersionComparator.normalizeBundleIdentifier(app.bundleIdentifier)
                        LCSourceAppBanner(
                            app: app,
                            source: source,
                            installState: installStateProvider(app),
                            isInstalling: installingBundleID == normalizedID,
                            isBusy: isBusy,
                            installAction: onInstall
                        )
                    }
                    if filteredApps.isEmpty {
                        if source.apps.isEmpty || isFiltering {
                            Text("lc.sources.section.noApps".loc)
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    } else if filteredApps.count > 50 {
                        Text("lc.sources.section.tooManyApps".loc)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            } else if item.source == nil && item.isLoading {
                ProgressView("lc.sources.loading".loc)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

private struct LCSourceAppBanner: View {
    let app: AltStoreSourceApp
    let source: AltStoreSource
    let installState: LCSourceInstallState
    let isInstalling: Bool
    let isBusy: Bool
    let installAction: (AltStoreSourceApp) -> Void

    @AppStorage("dynamicColors") private var dynamicColors = true
    @Environment(\\.colorScheme) var colorScheme

    private var isAlreadyInstalled: Bool {
        if case .installed = installState {
            return true
        }
        return false
    }

    private var primaryColor: Color {
        guard dynamicColors else { return Color("FontColor") }
        return app.tintColor ?? source.tintColor ?? Color("FontColor")
    }

    private var textColor: Color {
        _ = colorScheme == .dark
        let color = dynamicColors ? primaryColor : Color("FontColor")
        return color.readableTextColor()
    }

    private var backgroundColor: Color {
        dynamicColors ? primaryColor.opacity(0.5) : Color("AppBannerBG")
    }

    private var remoteVersionText: String {
        guard let latest = app.latestVersion else { return "" }
        return LCSourceVersionComparator.formatVersion(shortVersion: latest.version, buildVersion: latest.buildVersion)
    }

    private var metadataText: String {
        let remoteText = remoteVersionText
        guard !remoteText.isEmpty else {
            return app.bundleIdentifier
        }
        if case let .updateAvailable(instVer, instBuild) = installState {
            let instText = LCSourceVersionComparator.formatVersion(shortVersion: instVer, buildVersion: instBuild)
            let diffText = "lc.sources.versionDiff %@ %@".localizeWithFormat(instText, remoteText)
            return "\\(diffText) • \\(app.bundleIdentifier)"
        }
        return "\\(remoteText) • \\(app.bundleIdentifier)"
    }

    private var subtitleText: String {
        if let subtitle = app.subtitle, !subtitle.isEmpty {
            return subtitle
        }
        if let developer = app.developerName, !developer.isEmpty {
            return developer
        }
        return ""
    }

    private var buttonTitle: String {
        switch installState {
        case .notInstalled:
            return "lc.common.install".loc
        case .updateAvailable:
            return "lc.sources.action.update".loc
        case .installed:
            return "lc.sources.status.installed".loc
        }
    }

    private var buttonFillColor: Color {
        switch installState {
        case .installed:
            return Color(red: 0x1C / 255.0, green: 0x26 / 255.0, blue: 0x21 / 255.0)
        case .updateAvailable:
            return Color(red: 0x00 / 255.0, green: 0xDC / 255.0, blue: 0x82 / 255.0)
        case .notInstalled:
            return dynamicColors ? primaryColor : Color("FontColor")
        }
    }

    private var buttonTextColor: Color {
        switch installState {
        case .installed:
            return Color(red: 0x8E / 255.0, green: 0xA4 / 255.0, blue: 0x98 / 255.0)
        case .updateAvailable:
            return Color(red: 0x04 / 255.0, green: 0x12 / 255.0, blue: 0x0B / 255.0)
        case .notInstalled:
            var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
            if UIColor(buttonFillColor).getRed(&r, green: &g, blue: &b, alpha: &a) {
                let lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
                if lum > 0.52 {
                    return Color(red: 0x04 / 255.0, green: 0x12 / 255.0, blue: 0x0B / 255.0)
                }
            }
            return .white
        }
    }

    private var buttonBorderColor: Color {
        switch installState {
        case .installed:
            return Color.white.opacity(0.08)
        case .updateAvailable:
            return Color.white.opacity(0.28)
        case .notInstalled:
            return Color.white.opacity(0.14)
        }
    }

    var body: some View {
        HStack {
            HStack(alignment: .center, spacing: 12) {
                SourceIconView(url: app.iconURL)
                    .frame(width: 60, height: 60)
                    .clipShape(RoundedRectangle(cornerRadius: 12))
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 6) {
                        Text(app.name)
                            .font(.system(size: 16)).bold()
                        if app.isBeta {
                            Text("lc.sources.badge.beta".loc.uppercased())
                                .font(.system(size: 9, weight: .heavy))
                                .foregroundColor(.white)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 3)
                                .background(Capsule().fill(Color.orange))
                        }
                    }
                    Text(metadataText)
                        .font(.system(size: 12))
                        .foregroundColor(textColor)
                        .lineLimit(1)
                    if !subtitleText.isEmpty {
                        Text(subtitleText)
                            .font(.system(size: 11))
                            .foregroundColor(textColor)
                            .lineLimit(1)
                    }
                }
            }
            .allowsHitTesting(false)
            Spacer()
            Button {
                installAction(app)
            } label: {
                Group {
                    if isInstalling {
                        ProgressView()
                            .tint(buttonTextColor)
                    } else {
                        Text(buttonTitle)
                            .font(.system(size: 14, weight: .bold))
                            .foregroundColor(buttonTextColor)
                            .lineLimit(1)
                    }
                }
                .padding(.horizontal, 14)
                .frame(minWidth: 72, minHeight: 32)
            }
            .buttonStyle(BasicButtonStyle())
            .disabled(isInstalling || isAlreadyInstalled || isBusy)
            .allowsHitTesting(!isInstalling && !isAlreadyInstalled && !isBusy)
            .fixedSize(horizontal: true, vertical: false)
            .background(
                Capsule().fill(buttonFillColor)
            )
            .overlay(
                Capsule().strokeBorder(buttonBorderColor, lineWidth: 0.8)
            )
            .clipShape(Capsule())
        }
        .padding()
        .frame(height: 88)
        .background {
            RoundedRectangle(cornerSize: CGSize(width: 22, height: 22))
                .fill(backgroundColor)
        }
    }
}

private struct LCScrollViewPullRefreshSupport: UIViewRepresentable {
    let onRefresh: @Sendable () async -> Void

    final class Coordinator: NSObject {
        var onRefresh: @Sendable () async -> Void

        init(onRefresh: @escaping @Sendable () async -> Void) {
            self.onRefresh = onRefresh
        }

        @objc func handleRefresh(_ sender: UIRefreshControl) {
            let action = onRefresh
            Task { @MainActor in
                await action()
                sender.endRefreshing()
            }
        }
    }

    func makeCoordinator() -> Coordinator {
        Coordinator(onRefresh: onRefresh)
    }

    func makeUIView(context: Context) -> UIView {
        let view = UIView(frame: .zero)
        view.isHidden = true
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ uiView: UIView, context: Context) {
        context.coordinator.onRefresh = onRefresh
        DispatchQueue.main.async {
            var current: UIView? = uiView.superview
            while let candidate = current {
                if let scrollView = candidate as? UIScrollView {
                    scrollView.alwaysBounceVertical = true
                    if #unavailable(iOS 16.0), scrollView.refreshControl == nil {
                        let control = UIRefreshControl()
                        control.addTarget(
                            context.coordinator,
                            action: #selector(Coordinator.handleRefresh(_:)),
                            for: .valueChanged
                        )
                        scrollView.refreshControl = control
                    }
                    break
                }
                current = candidate.superview
            }
        }
    }
}

@MainActor
private enum LCSourceAppInstaller {
    nonisolated static func decompress(_ path: String, _ destination: String, _ progress: Progress) async -> Int32 {
        extract(path, destination, progress)
    }

    static func installIpa(
        at url: URL,
        sharedModel: SharedModel,
        progress installProgress: Progress,
        silentOverwrite: Bool
    ) async throws -> String? {
        let fm = FileManager.default
        let extractRoot = fm.temporaryDirectory.appendingPathComponent("LCSourceExtract-\\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: extractRoot, withIntermediateDirectories: true)
        defer {
            try? fm.removeItem(at: extractRoot)
        }

        let decompressProgress = Progress.discreteProgress(totalUnitCount: 100)
        installProgress.addChild(decompressProgress, withPendingUnitCount: 80)

        guard await decompress(url.path, extractRoot.path, decompressProgress) == 0 else {
            throw "lc.appList.urlFileIsNotIpaError".loc
        }

        let payloadPath = extractRoot.appendingPathComponent("Payload")
        guard fm.fileExists(atPath: payloadPath.path) else {
            throw "lc.appList.bundleNotFondError".loc
        }
        let payloadContents = try fm.contentsOfDirectory(atPath: payloadPath.path)
        guard let appBundleName = payloadContents.first(where: { $0.hasSuffix(".app") }) else {
            throw "lc.appList.bundleNotFondError".loc
        }

        let appFolderPath = payloadPath.appendingPathComponent(appBundleName)
        guard let newAppInfo = LCAppInfo(bundlePath: appFolderPath.path) else {
            throw "lc.appList.infoPlistCannotReadError".loc
        }

        let newBundleId = (newAppInfo.bundleIdentifier() ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let newBundleIdLower = LCSourceVersionComparator.normalizeBundleIdentifier(newBundleId)
        guard !newBundleIdLower.isEmpty && newBundleIdLower != "unknown" else {
            throw "lc.appList.infoPlistCannotReadError".loc
        }

        func bundleIdentifiers(at folder: URL) -> Set<String> {
            var ids = Set<String>()
            if let info = NSDictionary(contentsOf: folder.appendingPathComponent("Info.plist")) as? [String: Any] {
                if let id = info["CFBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(LCSourceVersionComparator.normalizeBundleIdentifier(id))
                }
                if let id = info["LCBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(LCSourceVersionComparator.normalizeBundleIdentifier(id))
                }
            }
            if let info = NSDictionary(contentsOf: folder.appendingPathComponent("LCAppInfo.plist")) as? [String: Any] {
                if let id = info["LCOrignalBundleIdentifier"] as? String, !id.isEmpty {
                    ids.insert(LCSourceVersionComparator.normalizeBundleIdentifier(id))
                }
            }
            return ids
        }

        var appRelativePath = "\\(newBundleId.sanitizeNonACSII()).app"
        var outputFolder = LCPath.bundlePath.appendingPathComponent(appRelativePath)
        var appToReplace: LCAppModel? = nil
        var upgradeFinalURL: URL? = nil
        var upgradeStagingURL: URL? = nil

        let memoryHits = (sharedModel.apps + sharedModel.hiddenApps).filter { app in
            if app.isBuiltInSideStore {
                return false
            }
            return LCSourceVersionComparator.normalizeBundleIdentifier(app.appInfo.bundleIdentifier()) == newBundleIdLower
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
        } else {
            let roots: [(URL, Bool)] = [(LCPath.lcGroupBundlePath, true), (LCPath.bundlePath, false)]
            scanRoots: for (base, shared) in roots {
                guard let names = try? fm.contentsOfDirectory(atPath: base.path) else {
                    continue
                }
                for name in names where name.hasSuffix(".app") {
                    let folder = base.appendingPathComponent(name)
                    if bundleIdentifiers(at: folder).contains(newBundleIdLower) {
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
            if !(try await LCUtils.authenticateUser()) {
                return nil
            }
        }

        let stageRoot = fm.temporaryDirectory.appendingPathComponent("LCSourceUpgrade-\\(UUID().uuidString)", isDirectory: true)
        defer {
            try? fm.removeItem(at: stageRoot)
        }

        if matchedModel != nil || matchedFolder != nil {
            if let model = matchedModel {
                if model.isAppRunning {
                    throw "lc.container.inUse".loc
                }
                if #available(iOS 16.0, *) {
                    for folderName in model.ownedDataFolderNames() {
                        if MultitaskManager.isUsing(container: folderName) {
                            throw "lc.container.inUse".loc
                        }
                    }
                }
                for container in model.appInfo.containers {
                    if container.storageBookMark != nil || container.folderName.isEmpty {
                        continue
                    }
                    if let runningLC = LCSharedUtils.getContainerUsingLCScheme(withFolderName: container.folderName) {
                        throw String.localizedStringWithFormat("lc.appSettings.appOpenInOtherLc %@ %@".loc, runningLC, runningLC)
                    }
                }
            }

            if !silentOverwrite {
                let oldName = matchedModel?.displayName ?? (newAppInfo.displayName() ?? newBundleId)
                let oldVersion = matchedModel?.formattedVersion ?? "?"
                let newVersion = LCSourceVersionComparator.formatVersion(
                    shortVersion: newAppInfo.version(),
                    buildVersion: newAppInfo.buildVersion()
                )
                let title = String.localizedStringWithFormat("lc.appUpgrade.detectedTitle %@".loc, oldName)
                let message = String.localizedStringWithFormat("lc.appUpgrade.message %@ %@".loc, oldVersion, newVersion)
                let confirmed: Bool = await withUnsafeContinuation { continuation in
                    guard let presenter = LCAppDeletionPresenter.topViewController() else {
                        continuation.resume(returning: false)
                        return
                    }
                    var resumed = false
                    let finish: (Bool) -> Void = { val in
                        if resumed { return }
                        resumed = true
                        continuation.resume(returning: val)
                    }
                    let alert = UIAlertController(title: title, message: message, preferredStyle: .alert)
                    alert.addAction(UIAlertAction(title: "lc.appUpgrade.overwrite".loc, style: .default) { _ in finish(true) })
                    alert.addAction(UIAlertAction(title: "lc.common.cancel".loc, style: .cancel) { _ in finish(false) })
                    presenter.present(alert, animated: true)
                }
                guard confirmed else { return nil }
            }

            if matchedModel == nil, let folder = matchedFolder,
               let existingInfo = LCAppInfo(bundlePath: folder.path) {
                existingInfo.relativeBundlePath = matchedRelative
                existingInfo.isShared = matchedShared
                let delegate = sharedModel.apps.first(where: { $0.delegate != nil })?.delegate
                    ?? sharedModel.hiddenApps.first(where: { $0.delegate != nil })?.delegate
                matchedModel = LCAppModel(appInfo: existingInfo, delegate: delegate)
            }

            appToReplace = matchedModel
            appRelativePath = matchedRelative
            let finalParent = matchedShared ? LCPath.lcGroupBundlePath : LCPath.bundlePath
            try fm.createDirectory(at: finalParent, withIntermediateDirectories: true)
            upgradeFinalURL = finalParent.appendingPathComponent(matchedRelative)
            try fm.createDirectory(at: stageRoot, withIntermediateDirectories: true)
            outputFolder = stageRoot.appendingPathComponent(matchedRelative)
            upgradeStagingURL = outputFolder
        } else {
            try fm.createDirectory(at: LCPath.bundlePath, withIntermediateDirectories: true)
            if fm.fileExists(atPath: outputFolder.path) {
                appRelativePath = "\\(newBundleId.sanitizeNonACSII())_\\(Int(CFAbsoluteTimeGetCurrent())).app"
                outputFolder = LCPath.bundlePath.appendingPathComponent(appRelativePath)
            }
        }

        try fm.moveItem(at: appFolderPath, to: outputFolder)
        guard let finalNewApp = LCAppInfo(bundlePath: outputFolder.path) else {
            throw "lc.appList.appInfoInitError".loc
        }
        finalNewApp.relativeBundlePath = appRelativePath

        _ = LCSideStoreCertAutoSync.syncIfNeeded()
        var signError: String? = nil
        var signSuccess = false
        let shouldSkipSign = (appToReplace?.uiDontSign ?? false) || LCUtils.appGroupUserDefault.bool(forKey: "LCDontSignApp")
        await withUnsafeContinuation { (c: UnsafeContinuation<Void, Never>) in
            if shouldSkipSign {
                finalNewApp.dontSign = true
            }
            finalNewApp.patchExecAndSignIfNeed(completionHandler: { success, error in
                signError = error
                signSuccess = success
                c.resume()
            }, progressHandler: { signProgress in
                if let signProgress {
                    installProgress.addChild(signProgress, withPendingUnitCount: 20)
                }
            }, forceSign: false)
        }

        var nonFatalWarning: String? = nil
        if let signError {
            if signSuccess {
                nonFatalWarning = "\\("lc.appList.signSuccessWithError".loc)\\n\\n\\(signError)"
            } else {
                nonFatalWarning = signError.loc
            }
        }

        if let appToReplace {
            LCAppModel.copy(fromApp: appToReplace, toAppInfo: finalNewApp)
            finalNewApp.isShared = matchedShared
            finalNewApp.remark = appToReplace.appInfo.remark
        } else {
            finalNewApp.spoofSDKVersion = true
        }
        finalNewApp.installationDate = Date.now

        if let finalURL = upgradeFinalURL, let stagingURL = upgradeStagingURL {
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
            } catch {
                if fm.fileExists(atPath: backupURL.path) && !fm.fileExists(atPath: finalURL.path) {
                    try? fm.moveItem(at: backupURL, to: finalURL)
                }
                throw String.localizedStringWithFormat("lc.appUpgrade.failed %@".loc, error.localizedDescription)
            }
            finalNewApp.setBundlePath(finalURL.path)
            finalNewApp.relativeBundlePath = finalURL.lastPathComponent
            finalNewApp.isShared = matchedShared
            finalNewApp.clearIconCache()
            finalNewApp.save()
            NSLog("[LC] Source overwrite upgrade \\(finalURL.lastPathComponent)")
        }

        let delegate = appToReplace?.delegate
            ?? sharedModel.apps.first(where: { $0.delegate != nil })?.delegate
            ?? sharedModel.hiddenApps.first(where: { $0.delegate != nil })?.delegate

        if let appToReplace {
            let newAppModel = LCAppModel(appInfo: finalNewApp, delegate: delegate)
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
                if let idx = sharedModel.hiddenApps.firstIndex(where: { $0 == appToReplace }) {
                    sharedModel.hiddenApps[idx] = newAppModel
                } else {
                    sharedModel.hiddenApps.removeAll { $0 == appToReplace }
                    sharedModel.hiddenApps.append(newAppModel)
                }
            } else {
                if let idx = sharedModel.apps.firstIndex(where: { $0 == appToReplace }) {
                    sharedModel.apps[idx] = newAppModel
                } else {
                    sharedModel.apps.removeAll { $0 == appToReplace }
                    sharedModel.apps.append(newAppModel)
                }
            }
            if !newAppModel.uiIsHidden,
               let urlSchemes = finalNewApp.urlSchemes() as? [Any],
               !urlSchemes.isEmpty,
               let sharedDefaults = UserDefaults.lcShared() {
                sharedDefaults.mutableArrayValue(forKey: "LCGuestURLSchemes").addObjects(from: urlSchemes)
            }
        } else {
            let newAppModel = LCAppModel(appInfo: finalNewApp, delegate: delegate)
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
            if let urlSchemes = finalNewApp.urlSchemes() as? [Any],
               !urlSchemes.isEmpty,
               let sharedDefaults = UserDefaults.lcShared() {
                sharedDefaults.mutableArrayValue(forKey: "LCGuestURLSchemes").addObjects(from: urlSchemes)
            }
        }

        return nonFatalWarning
    }
}"""

    patch_file(
        path,
        [
            (target_models, replacement_models),
            (target_responses, replacement_responses),
            (target_vm, replacement_vm),
            (target_load_stored, replacement_load_stored),
            (target_loader_net, replacement_loader_net),
            (target_loader, replacement_loader),
            (target_view, replacement_view),
            (target_lifecycle, replacement_lifecycle),
            (target_actions, replacement_actions),
            (target_manage_sheet, replacement_manage_sheet),
            (target_attempt_add, replacement_attempt_add),
            (target_section_and_banner, replacement_section_and_banner),
        ],
    )


def patch_xcstrings(lc_root: Path) -> None:
    path = lc_root / "Resources/Localizable.xcstrings"
    data = json.loads(path.read_text(encoding="utf-8"))
    strings = data["strings"]

    # 1. Fill upstream keys missing zh-Hans
    existing_zh_additions = {
        "lc.appSettings.classicModeDesc": "（实验性）引导系统以合适分辨率显示应用，在 iPadOS 上若应用不原生支持 iPad 将以 iPhone 模式显示",
        "lc.appSettings.selected32BitEmulator": "32 位模拟器",
        "lc.settings.selected32BitEmulator": "默认 32 位模拟器",
    }
    for key, zh_val in existing_zh_additions.items():
        entry = strings.setdefault(key, {"extractionState": "manual", "localizations": {}})
        locs = entry.setdefault("localizations", {})
        if "zh-Hans" not in locs:
            locs["zh-Hans"] = {"stringUnit": {"state": "translated", "value": zh_val}}

    strings.pop("lc.sources.updateHost", None)
    strings.pop("lc.sources.batchUpdate.button %lld", None)

    # 2. Add new auto-share & batch-share keys (en + zh-Hans)
    new_entries = {
        "lc.settings.upgradeSelf": (
            "Upgrade LiveContainer App",
            "升级 LiveContainer 自身",
        ),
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
            "即将把现有的 %lld 个私有 App 全部转为共享 App，供多 LiveContainer 与多任务直接使用，运行中的 App 将自动跳过",
        ),
        "lc.settings.multiLC.convertAllPrivateResult %lld %lld": (
            "Converted %lld app(s) to Shared App, skipped %lld.",
            "已转换 %lld 个为共享 App，跳过 %lld 个",
        ),
        "lc.settings.multiLC.convertAllPrivateResultNone": (
            "No private apps need to be converted. All apps are already Shared Apps.",
            "当前没有需要转换的私有 App，所有 App 均已为共享 App",
        ),
        "lc.settings.multiLC.sharedAppUnavailable": (
            "App Group is unavailable. Please install LiveContainer via SideStore, AltStore, or a certificate with App Group enabled.",
            "当前 App Group 不可用，请确认已通过 SideStore、AltStore 或开启 App Group 的证书安装 LiveContainer",
        ),
        "lc.settings.multiLC.cannotConvertBuiltinSideStore": (
            "Built-in SideStore cannot be converted to a Shared App.",
            "内置 SideStore 不可转换为共享 App",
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
            "这是共享 App，删除后主 LiveContainer 与 LiveContainer2 都将移除此应用，请选择是否保留用户数据",
        ),
        "lc.appDelete.privateHasData": (
            "Choose whether to delete only the app, or permanently delete the app together with its user data.",
            "请选择仅删除应用本体，或连同用户数据一起彻底删除",
        ),
        "lc.appDelete.sharedNoData": (
            "This is a Shared App. Deleting it removes the app from both the primary LiveContainer and LiveContainer2.",
            "这是共享 App，删除后主 LiveContainer 与 LiveContainer2 都将移除此应用",
        ),
        "lc.appDelete.privateNoData": (
            "This will delete the app.",
            "将删除此应用",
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
            "当前版本 %@，新安装包版本 %@，是否直接覆盖升级？（将保留原有用户数据与共享状态）",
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
            "共享目录里已有其他 App 占用该安装位置，无法覆盖升级",
        ),
        "lc.sources.addSource": (
            "Add Source",
            "添加软件源",
        ),
        "lc.sources.addSourcePrompt": (
            "Add Source",
            "添加软件源",
        ),
        "lc.sources.empty": (
            "No sources added yet",
            "当前暂无软件源",
        ),
        "lc.sources.versionDiff %@ %@": (
            "Installed %@ → Latest %@",
            "已装 %@ → 最新 %@",
        ),
        "lc.sources.action.update": (
            "Update",
            "更新",
        ),
        "lc.sources.status.installed": (
            "Installed",
            "已安装",
        ),
        "lc.sources.reinstall.title %@": (
            "Reinstall \"%@\"?",
            "重新安装「%@」？",
        ),
        "lc.sources.reinstall.message %@": (
            "Version %@ is already up to date. Overwrite and reinstall now? User data and shared state will be kept",
            "当前已是最新版本（%@），是否重新覆盖安装？（保留原有用户数据与共享状态）",
        ),
        "lc.sources.reinstall.confirm": (
            "Reinstall",
            "重新安装",
        ),
        "lc.sources.installInProgress": (
            "Another installation or update is currently in progress",
            "当前已有安装或更新任务正在进行，请稍候",
        ),
        "lc.sources.batchInstall.availableCount %lld": (
            "%lld app(s) available to install",
            "发现 %lld 款应用可安装",
        ),
        "lc.sources.batchInstall.action": (
            "Install All",
            "一键安装",
        ),
        "lc.sources.batchInstall.progress %lld %lld %@": (
            "Installing %lld/%lld: %@",
            "正在安装 %lld/%lld：%@",
        ),
        "lc.sources.batchInstall.completed %lld": (
            "Installed %lld app(s)",
            "已完成 %lld 款应用安装",
        ),
        "lc.sources.batchInstall.partial %lld %lld": (
            "Installed %lld app(s), %lld failed",
            "已安装 %lld 款，%lld 款失败",
        ),
        "lc.sources.batchUpdate.availableCount %lld": (
            "%lld update(s) available",
            "发现 %lld 款应用可更新",
        ),
        "lc.sources.batchUpdate.action": (
            "Update All",
            "一键更新",
        ),
        "lc.sources.batchUpdate.progress %lld %lld %@": (
            "Updating %lld/%lld: %@",
            "正在更新 %lld/%lld：%@",
        ),
        "lc.sources.batchUpdate.completed %lld": (
            "Updated %lld app(s)",
            "已完成 %lld 款应用更新",
        ),
        "lc.sources.batchUpdate.partial %lld %lld": (
            "Updated %lld app(s), %lld failed",
            "已更新 %lld 款，%lld 款失败",
        ),
    }

    for key, (en_val, zh_val) in new_entries.items():
        if "。" in zh_val:
            raise RuntimeError(f"Forbidden Chinese period in custom zh-Hans entry {key}: {zh_val}")
        if "宿主" in zh_val:
            raise RuntimeError(f"Forbidden '宿主' jargon in custom zh-Hans entry {key}: {zh_val}")
        strings[key] = {
            "extractionState": "manual",
            "localizations": {
                "en": {"stringUnit": {"state": "translated", "value": en_val}},
                "zh-Hans": {"stringUnit": {"state": "translated", "value": zh_val}},
            },
        }

    # Remove trailing Chinese full-stop '。' and forbid '宿主' across all zh-Hans strings globally
    for k, entry in strings.items():
        zh_unit = entry.get("localizations", {}).get("zh-Hans", {}).get("stringUnit")
        if zh_unit and isinstance(zh_unit.get("value"), str):
            if zh_unit["value"].endswith("。"):
                zh_unit["value"] = zh_unit["value"].rstrip("。")
            if "宿主" in zh_unit["value"]:
                raise RuntimeError(f"Forbidden '宿主' jargon found in key {k}: {zh_unit['value']}")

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
    patch_shared_model(lc_root)
    write_source_state_core(lc_root)
    write_side_store_cert_auto_sync(lc_root)
    patch_app_entry_and_tab_view(lc_root)
    patch_app_info(lc_root)
    patch_app_model(lc_root)
    patch_install_overwrite(lc_root)
    patch_app_list_view(lc_root)
    patch_sources_view(lc_root)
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
