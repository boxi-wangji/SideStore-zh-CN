import Foundation
import XCTest

final class LCSourcesCoreXCTests: XCTestCase {
    private let feedCandidates: [LCSourceBatchCandidate] = [
        LCSourceBatchCandidate(bundleIdentifier: "app.californiaenglish.ios", remoteVersion: "1.8.0", remoteBuild: "11", hasDownloadURL: true),
        LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.taskview", remoteVersion: "1.2.0", remoteBuild: "7", hasDownloadURL: true),
        LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.remotepc", remoteVersion: "1.4.0", remoteBuild: "6", hasDownloadURL: true),
    ]

    func testFreshInstallStateSelectsAllThreeInstallableApps() {
        let installed: [String: LCInstalledAppRecord] = [:]
        XCTAssertEqual(
            LCSourceBatchUpdatePlanner.selectInstallableIndices(candidates: feedCandidates, installed: installed),
            [0, 1, 2]
        )
        XCTAssertEqual(
            LCSourceBatchUpdatePlanner.selectUpdatableIndices(candidates: feedCandidates, installed: installed),
            []
        )
        for candidate in feedCandidates {
            XCTAssertEqual(
                LCSourceVersionComparator.evaluate(
                    remoteVersion: candidate.remoteVersion,
                    remoteBuild: candidate.remoteBuild,
                    installed: nil
                ),
                .notInstalled
            )
        }
    }

    func testAllInstalledAtMatchingVersionProducesEmptyBatchLists() {
        let installed: [String: LCInstalledAppRecord] = [
            "app.californiaenglish.ios": LCInstalledAppRecord(bundleIdentifier: "app.californiaenglish.ios", shortVersion: "1.8.0", buildVersion: "11", isShared: true),
            "com.boxiwangji.taskview": LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.taskview", shortVersion: "1.2.0", buildVersion: "7", isShared: true),
            "com.boxiwangji.remotepc": LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.remotepc", shortVersion: "1.4.0", buildVersion: "6", isShared: true),
        ]
        XCTAssertEqual(
            LCSourceBatchUpdatePlanner.selectInstallableIndices(candidates: feedCandidates, installed: installed),
            []
        )
        XCTAssertEqual(
            LCSourceBatchUpdatePlanner.selectUpdatableIndices(candidates: feedCandidates, installed: installed),
            []
        )
        for candidate in feedCandidates {
            let key = LCSourceVersionComparator.normalizeBundleIdentifier(candidate.bundleIdentifier)
            let state = LCSourceVersionComparator.evaluate(
                remoteVersion: candidate.remoteVersion,
                remoteBuild: candidate.remoteBuild,
                installed: installed[key]
            )
            XCTAssertEqual(
                state,
                .installed(installedVersion: installed[key]!.shortVersion, installedBuild: installed[key]!.buildVersion)
            )
        }
    }

    func testRemoteVersionOrBuildBumpFlipsToUpdateAvailableOnRefresh() {
        let installed: [String: LCInstalledAppRecord] = [
            "app.californiaenglish.ios": LCInstalledAppRecord(bundleIdentifier: "app.californiaenglish.ios", shortVersion: "1.8.0", buildVersion: "11", isShared: true),
            "com.boxiwangji.taskview": LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.taskview", shortVersion: "1.2.0", buildVersion: "7", isShared: true),
            "com.boxiwangji.remotepc": LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.remotepc", shortVersion: "1.4.0", buildVersion: "6", isShared: true),
        ]
        let refreshed: [LCSourceBatchCandidate] = [
            LCSourceBatchCandidate(bundleIdentifier: "app.californiaenglish.ios", remoteVersion: "1.8.0", remoteBuild: "11", hasDownloadURL: true),
            LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.taskview", remoteVersion: "1.2.0", remoteBuild: "8", hasDownloadURL: true),
            LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.remotepc", remoteVersion: "1.5.0", remoteBuild: "1", hasDownloadURL: true),
        ]
        XCTAssertEqual(
            LCSourceVersionComparator.evaluate(remoteVersion: "1.2.0", remoteBuild: "8", installed: installed["com.boxiwangji.taskview"]),
            .updateAvailable(installedVersion: "1.2.0", installedBuild: "7")
        )
        XCTAssertEqual(
            LCSourceVersionComparator.evaluate(remoteVersion: "1.5.0", remoteBuild: "1", installed: installed["com.boxiwangji.remotepc"]),
            .updateAvailable(installedVersion: "1.4.0", installedBuild: "6")
        )
        XCTAssertEqual(
            LCSourceBatchUpdatePlanner.selectUpdatableIndices(candidates: refreshed, installed: installed),
            [1, 2]
        )
        XCTAssertEqual(
            LCSourceBatchUpdatePlanner.selectInstallableIndices(candidates: refreshed, installed: installed),
            []
        )
    }

    func testMixedInstallableAndUpdatableWithMultiSourceDeduplication() {
        let installed: [String: LCInstalledAppRecord] = [
            "app.californiaenglish.ios": LCInstalledAppRecord(bundleIdentifier: "app.californiaenglish.ios", shortVersion: "1.8.0", buildVersion: "11", isShared: true),
            "com.boxiwangji.taskview": LCInstalledAppRecord(bundleIdentifier: "com.boxiwangji.taskview", shortVersion: "1.2.0", buildVersion: "6", isShared: true),
        ]
        let mixed: [LCSourceBatchCandidate] = [
            LCSourceBatchCandidate(bundleIdentifier: "app.californiaenglish.ios", remoteVersion: "1.8.0", remoteBuild: "11", hasDownloadURL: true),
            LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.taskview", remoteVersion: "1.2.0", remoteBuild: "7", hasDownloadURL: true),
            LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.remotepc", remoteVersion: "1.4.0", remoteBuild: "5", hasDownloadURL: true),
            LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.missingurl", remoteVersion: "1.0.0", remoteBuild: "1", hasDownloadURL: false),
            LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.newapp", remoteVersion: "1.0.0", remoteBuild: "1", hasDownloadURL: true),
            LCSourceBatchCandidate(bundleIdentifier: "com.boxiwangji.taskview", remoteVersion: "1.2.0", remoteBuild: "9", hasDownloadURL: true),
            LCSourceBatchCandidate(bundleIdentifier: "COM.BOXIWANGJI.REMOTEPC", remoteVersion: "1.4.0", remoteBuild: "6", hasDownloadURL: true),
        ]
        XCTAssertEqual(
            LCSourceBatchUpdatePlanner.selectUpdatableIndices(candidates: mixed, installed: installed),
            [5]
        )
        XCTAssertEqual(
            LCSourceBatchUpdatePlanner.selectInstallableIndices(candidates: mixed, installed: installed),
            [6, 4]
        )
    }
}
