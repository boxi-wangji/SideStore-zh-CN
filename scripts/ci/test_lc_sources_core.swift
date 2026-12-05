import Foundation

private func expect(_ condition: @autoclosure () -> Bool, _ message: String, file: StaticString = #file, line: UInt = #line) {
    if !condition() {
        fputs("FAIL [\(file):\(line)] \(message)\n", stderr)
        exit(1)
    }
}

private struct FlexibleFeedAppProbe: Decodable {
    let version: String?
    let buildVersion: String?
    enum CodingKeys: String, CodingKey {
        case version
        case buildVersion
        case buildNumber
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .version)
        let bv = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .buildVersion)
        let bn = LCSourceFeedFlexibleValue.decodeString(from: c, forKey: .buildNumber)
        buildVersion = LCSourceFeedFlexibleValue.resolveBuildVersion(primary: bv, secondary: bn)
    }
}

func runAllTests() throws {
    // 1. Version & Build boundary tests
    let installed111_3 = LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.remotepc", shortVersion: "1.1.1", buildVersion: "3", isShared: true)
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.2.0", remoteBuild: "4", installed: installed111_3)
            == .updateAvailable(installedVersion: "1.1.1", installedBuild: "3"),
        "1.1.1(3) -> 1.2.0(4) must be updateAvailable"
    )

    let installed110_5 = LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.taskview", shortVersion: "1.1.0", buildVersion: "5", isShared: true)
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.1.0", remoteBuild: "6", installed: installed110_5)
            == .updateAvailable(installedVersion: "1.1.0", installedBuild: "5"),
        "1.1.0(5) -> 1.1.0(6) same shortVersion higher build must be updateAvailable"
    )

    let installed110_9 = LCInstalledAppRecord(bundleIdentifier: "app.californiaenglish.ios", shortVersion: "1.1.0", buildVersion: "9", isShared: true)
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.1.0", remoteBuild: "10", installed: installed110_9)
            == .updateAvailable(installedVersion: "1.1.0", installedBuild: "9"),
        "1.1.0(9) -> 1.1.0(10) multi-digit numeric build must be updateAvailable"
    )

    let installed120_4 = LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.remotepc", shortVersion: "1.2.0", buildVersion: "4", isShared: true)
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.2.0", remoteBuild: "4", installed: installed120_4)
            == .installed(installedVersion: "1.2.0", installedBuild: "4"),
        "1.2.0(4) == 1.2.0(4) must be installed"
    )

    let installed180_11 = LCInstalledAppRecord(bundleIdentifier: "app.californiaenglish.ios", shortVersion: "1.8.0", buildVersion: "11", isShared: true)
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.8.0", remoteBuild: "11", installed: installed180_11)
            == .installed(installedVersion: "1.8.0", installedBuild: "11"),
        "1.8.0(11) == 1.8.0(11) must be installed"
    )

    // Installed newer than remote -> installed
    let installed130_1 = LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.remotepc", shortVersion: "1.3.0", buildVersion: "1", isShared: true)
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.2.0", remoteBuild: "99", installed: installed130_1)
            == .installed(installedVersion: "1.3.0", installedBuild: "1"),
        "installed 1.3.0(1) > remote 1.2.0(99) must stay installed"
    )

    // Equivalent trailing .0 and leading v
    let installed12_4 = LCInstalledAppRecord(bundleIdentifier: "com.example.demo", shortVersion: "1.2", buildVersion: "04", isShared: false)
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "v1.2.0", remoteBuild: "4", installed: installed12_4)
            == .installed(installedVersion: "1.2", installedBuild: "04"),
        "1.2(04) vs v1.2.0(4) must be treated as equal (installed)"
    )

    // Remote without buildVersion when shortVersion matches -> installed
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.8.0", remoteBuild: nil, installed: installed180_11)
            == .installed(installedVersion: "1.8.0", installedBuild: "11"),
        "missing remote buildVersion with equal shortVersion must stay installed"
    )

    // Not installed -> notInstalled
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.0.0", remoteBuild: "1", installed: nil) == .notInstalled,
        "nil installed record must be notInstalled"
    )

    // 2. Scan both Private Applications & Shared Applications (case-insensitive + LCOrignalBundleIdentifier)
    let fm = FileManager.default
    let tempRoot = fm.temporaryDirectory.appendingPathComponent("LCSourcesUnitTest-\(UUID().uuidString)", isDirectory: true)
    defer { try? fm.removeItem(at: tempRoot) }
    let privateApps = tempRoot.appendingPathComponent("Applications", isDirectory: true)
    let sharedApps = tempRoot.appendingPathComponent("Shared/Applications", isDirectory: true)
    try fm.createDirectory(at: privateApps, withIntermediateDirectories: true)
    try fm.createDirectory(at: sharedApps, withIntermediateDirectories: true)

    // Shared app: 加州英语 1.8.0 (11)
    let caliFolder = sharedApps.appendingPathComponent("app.californiaenglish.ios.app", isDirectory: true)
    try fm.createDirectory(at: caliFolder, withIntermediateDirectories: true)
    let caliPlist: NSDictionary = [
        "CFBundleIdentifier": "App.CaliforniaEnglish.IOS",
        "CFBundleShortVersionString": "1.8.0",
        "CFBundleVersion": "11"
    ]
    expect(caliPlist.write(to: caliFolder.appendingPathComponent("Info.plist"), atomically: true), "write cali Info.plist")

    // Shared app using doUseLCBundleId (CFBundleIdentifier rewritten to com.kdt.livecontainer, real ID in LCAppInfo.plist)
    let taskFolder = sharedApps.appendingPathComponent("com.boxiwangji.taskview.app", isDirectory: true)
    try fm.createDirectory(at: taskFolder, withIntermediateDirectories: true)
    let taskInfo: NSDictionary = [
        "CFBundleIdentifier": "com.kdt.livecontainer",
        "CFBundleShortVersionString": "1.1.0",
        "CFBundleVersion": "5"
    ]
    let taskLCInfo: NSDictionary = [
        "doUseLCBundleId": true,
        "LCOrignalBundleIdentifier": "com.boxiwangji.taskview"
    ]
    expect(taskInfo.write(to: taskFolder.appendingPathComponent("Info.plist"), atomically: true), "write task Info.plist")
    expect(taskLCInfo.write(to: taskFolder.appendingPathComponent("LCAppInfo.plist"), atomically: true), "write task LCAppInfo.plist")

    // Private app: 远控电脑 1.2.0 (4)
    let remoteFolder = privateApps.appendingPathComponent("com.boxiwangji.remotepc.app", isDirectory: true)
    try fm.createDirectory(at: remoteFolder, withIntermediateDirectories: true)
    let remoteInfo: NSDictionary = [
        "CFBundleIdentifier": "com.boxiwangji.remotepc",
        "CFBundleShortVersionString": "1.2.0",
        "CFBundleVersion": "4"
    ]
    expect(remoteInfo.write(to: remoteFolder.appendingPathComponent("Info.plist"), atomically: true), "write remote Info.plist")

    let scanned = LCSourceVersionComparator.scanInstalledBundles(
        roots: [(sharedApps, true), (privateApps, false)]
    )
    expect(scanned.count == 3, "Expected 3 scanned apps across Shared & Private, got \(scanned.count)")
    expect(scanned["app.californiaenglish.ios"]?.formattedVersion == "1.8.0 (11)", "cali version mismatch")
    expect(scanned["app.californiaenglish.ios"]?.isShared == true, "cali should be marked shared")
    expect(scanned["com.boxiwangji.taskview"]?.formattedVersion == "1.1.0 (5)", "taskview LCOrignalBundleIdentifier lookup failed")
    expect(scanned["com.boxiwangji.remotepc"]?.formattedVersion == "1.2.0 (4)", "remotepc private lookup failed")
    expect(
        LCSourceVersionComparator.evaluate(remoteVersion: "1.1.0", remoteBuild: "6", installed: scanned["com.boxiwangji.taskview"])
            == .updateAvailable(installedVersion: "1.1.0", installedBuild: "5"),
        "taskview 1.1.0(5) -> remote 1.1.0(6) must be updateAvailable"
    )

    // 3. Default expansion & UserDefaults persistence across refresh / reload / tab switch
    let suiteName = "com.kdt.livecontainer.unit.\(UUID().uuidString)"
    guard let suite = UserDefaults(suiteName: suiteName) else {
        fputs("Unable to create test UserDefaults suite\n", stderr)
        exit(1)
    }
    defer { suite.removePersistentDomain(forName: suiteName) }

    let sourceA = URL(string: "http://10.0.0.130:18766/source.json")!
    let sourceATrailing = URL(string: "http://10.0.0.130:18766/source.json/")!
    let sourceB = URL(string: "https://example.com/altstore.json")!

    var store1 = LCSourceExpansionStore(defaults: suite)
    expect(store1.isExpanded(sourceA) == true, "Source A must default to expanded = true")
    expect(store1.isExpanded(sourceB) == true, "Source B must default to expanded = true")

    // Manually collapse Source B; leave Source A untouched (default expanded)
    let collapsedB = store1.toggleExpanded(for: sourceB)
    expect(collapsedB == false, "Toggling Source B once must set expanded = false")
    expect(store1.isExpanded(sourceA) == true, "Source A must remain expanded = true")
    expect(store1.isExpanded(sourceB) == false, "Source B must remain collapsed = false")

    // Simulate app restart / tab switch / refresh rebuilding state from UserDefaults
    var store2 = LCSourceExpansionStore(defaults: suite)
    expect(store2.isExpanded(sourceA) == true, "After reload/refresh, Source A must still be expanded = true")
    expect(store2.isExpanded(sourceATrailing) == true, "Canonical URL normalization must match")
    expect(store2.isExpanded(sourceB) == false, "After reload/refresh, manually collapsed Source B must stay false")

    // Remove Source B and re-check -> defaults back to true if re-added later
    store2.removeState(for: sourceB)
    let store3 = LCSourceExpansionStore(defaults: suite)
    expect(store3.isExpanded(sourceB) == true, "Removed source must default back to expanded = true when re-added")

    // 4. Flexible buildVersion / buildNumber JSON decoding (String & Int)
    let decoder = JSONDecoder()
    let p1 = try decoder.decode(FlexibleFeedAppProbe.self, from: Data(#"{"version":"1.8.0","buildVersion":"11"}"#.utf8))
    expect(p1.version == "1.8.0" && p1.buildVersion == "11", "String buildVersion failed")
    let p2 = try decoder.decode(FlexibleFeedAppProbe.self, from: Data(#"{"version":"1.8.0","buildNumber":12}"#.utf8))
    expect(p2.version == "1.8.0" && p2.buildVersion == "12", "Integer buildNumber fallback failed")

    // 5. Unified version formatting across Sources tab and App tab
    expect(
        LCSourceVersionComparator.formatVersion(shortVersion: "1.8.0", buildVersion: "11") == "1.8.0 (11)",
        "1.8.0 + 11 must format as 1.8.0 (11)"
    )
    expect(
        LCSourceVersionComparator.formatVersion(shortVersion: "1.2.0", buildVersion: "7") == "1.2.0 (7)",
        "1.2.0 + 7 must format as 1.2.0 (7)"
    )
    expect(
        LCSourceVersionComparator.formatVersion(shortVersion: "3.8.14", buildVersion: "3.8.14") == "3.8.14",
        "Identical shortVersion and buildVersion must not duplicate parentheses"
    )
    expect(
        LCSourceVersionComparator.formatVersion(shortVersion: "1.0.0", buildVersion: nil) == "1.0.0",
        "Nil buildVersion must return shortVersion"
    )
    expect(
        LCSourceVersionComparator.formatVersion(shortVersion: nil, buildVersion: nil) == "?",
        "Empty shortVersion and buildVersion must fallback to ?"
    )

    // 6. Default local home source seeding & user deletion respect
    let seedStdName = "com.kdt.livecontainer.seed.std.\(UUID().uuidString)"
    let seedGrpName = "com.kdt.livecontainer.seed.grp.\(UUID().uuidString)"
    guard let seedStd = UserDefaults(suiteName: seedStdName),
          let seedGrp = UserDefaults(suiteName: seedGrpName) else {
        fputs("Unable to create seed test UserDefaults suites\n", stderr)
        exit(1)
    }
    defer {
        seedStd.removePersistentDomain(forName: seedStdName)
        seedGrp.removePersistentDomain(forName: seedGrpName)
    }

    let seededInitial = LCSourceDefaultSeeder.seedDefaultHomeSourceIfNeeded(standardDefaults: seedStd, appGroupDefaults: seedGrp)
    expect(seededInitial == ["http://10.0.0.130:18766/source.json"], "First launch must seed default local home source")
    expect(seedStd.bool(forKey: LCSourceDefaultSeeder.seededFlagKey) == true, "standardDefaults seeded flag must be true")
    expect(seedGrp.bool(forKey: LCSourceDefaultSeeder.seededFlagKey) == true, "appGroupDefaults seeded flag must be true")

    // Simulate user manually deleting the source
    seedStd.set([String](), forKey: LCSourceDefaultSeeder.sourcesListKey)
    let afterManualDelete = LCSourceDefaultSeeder.seedDefaultHomeSourceIfNeeded(standardDefaults: seedStd, appGroupDefaults: seedGrp)
    expect(afterManualDelete.isEmpty, "Manual deletion of default source must be respected and never re-added")

    // Simulate primary LC fresh reinstall while LC2 kept appGroupDefaults alive
    let freshStdName = "com.kdt.livecontainer.seed.fresh.\(UUID().uuidString)"
    guard let freshStd = UserDefaults(suiteName: freshStdName) else { exit(1) }
    defer { freshStd.removePersistentDomain(forName: freshStdName) }
    let afterReinstall = LCSourceDefaultSeeder.seedDefaultHomeSourceIfNeeded(standardDefaults: freshStd, appGroupDefaults: seedGrp)
    expect(afterReinstall == ["http://10.0.0.130:18766/source.json"], "Fresh primary container reinstall must seed default source")

    // 7. Batch update candidate selection & multi-source deduplication
    let batchInstalled: [String: LCInstalledAppRecord] = [
        "app.californiaenglish.ios": LCInstalledAppRecord(bundleIdentifier: "app.californiaenglish.ios", shortVersion: "1.8.0", buildVersion: "11", isShared: true),
        "com.boxiwangji.taskview": LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.taskview", shortVersion: "1.2.0", buildVersion: "6", isShared: true),
        "com.boxiwangji.remotepc": LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.remotepc", shortVersion: "1.3.0", buildVersion: "5", isShared: true)
    ]
    let batchCandidates: [LCSourceBatchCandidate] = [
        LCSourceBatchCandidate(bundleIdentifier: "app.californiaenglish.ios", remoteVersion: "1.8.0", remoteBuild: "11", hasDownloadURL: true),
        LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.taskview", remoteVersion: "1.2.0", remoteBuild: "7", hasDownloadURL: true),
        LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.remotepc", remoteVersion: "1.4.0", remoteBuild: "6", hasDownloadURL: true),
        LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.uninstalled", remoteVersion: "1.0.0", remoteBuild: "1", hasDownloadURL: true),
        LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.taskview", remoteVersion: "1.2.0", remoteBuild: "8", hasDownloadURL: true)
    ]
    let selectedBatch = LCSourceBatchUpdatePlanner.selectUpdatableIndices(candidates: batchCandidates, installed: batchInstalled)
    expect(selectedBatch == [4, 2], "Batch update planner must pick newest taskview (idx 4) and remotepc (idx 2), got \(selectedBatch)")

    print("OK: All 35 LCSourceStateCore unit assertions passed!")
}

@main
struct LCSourcesCoreTestRunner {
    static func main() throws {
        try runAllTests()
    }
}
