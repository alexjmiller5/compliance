// Runs via `swift -e SOURCE BASE64_JSON` on the browser host. No installation or state.
// Direct AX is necessary: System Events can address a different Chrome instance
// despite filtering by unix id. The caller obtains this PID from CDP.
import AppKit
import ApplicationServices
import Foundation

struct Frame: Decodable { let x: Double; let y: Double; let width: Double; let height: Double }
struct Request: Decodable { let pid: Int32; let frame: Frame; let title: String; let nonce: String; let allowDuplicates: Bool? }
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8)); exit(1)
}
func attribute(_ element: AXUIElement, _ key: String) -> AnyObject? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success else { return nil }
    return value
}
func string(_ element: AXUIElement, _ key: String) -> String { attribute(element,key) as? String ?? "" }
func children(_ element: AXUIElement) -> [AXUIElement] { attribute(element,kAXChildrenAttribute) as? [AXUIElement] ?? [] }
func descendants(_ root: AXUIElement, _ test: (AXUIElement) -> Bool, depth: Int = 0) -> [AXUIElement] {
    if depth > 18 || string(root,kAXRoleAttribute) == "AXWebArea" { return [] }
    return (test(root) ? [root] : []) + children(root).flatMap { descendants($0,test,depth:depth+1) }
}
func unique(_ values: [AXUIElement], _ label: String) -> AXUIElement {
    guard values.count == 1 else { fail("Expected one \(label), found \(values.count); no deletion") }
    return values[0]
}
func press(_ element: AXUIElement) {
    guard AXUIElementPerformAction(element,kAXPressAction as CFString) == .success else { fail("Native control not actionable; unlock the browser host") }
    Thread.sleep(forTimeInterval:0.4)
}
func point(_ element: AXUIElement, _ key: String) -> CGPoint? {
    guard let value = attribute(element,key) else { return nil }
    var out = CGPoint.zero; return AXValueGetValue(value as! AXValue, .cgPoint, &out) ? out : nil
}
func size(_ element: AXUIElement, _ key: String) -> CGSize? {
    guard let value = attribute(element,key) else { return nil }
    var out = CGSize.zero; return AXValueGetValue(value as! AXValue, .cgSize, &out) ? out : nil
}
guard let encoded = CommandLine.arguments.last, let data = Data(base64Encoded:encoded),
      let request = try? JSONDecoder().decode(Request.self,from:data), !request.title.isEmpty,
      request.frame.width > 0 else { fail("Expected base64 JSON with pid, frame, title") }
guard AXIsProcessTrusted() else { fail("Accessibility access unavailable on browser host") }
let app = AXUIElementCreateApplication(request.pid)
func windows() -> [AXUIElement] { attribute(app,kAXWindowsAttribute) as? [AXUIElement] ?? [] }
func matchesFrame(_ window: AXUIElement) -> Bool {
    guard let p = point(window,kAXPositionAttribute), let s = size(window,kAXSizeAttribute) else { return false }
    return abs(p.x - request.frame.x) <= 3 && abs(p.y - request.frame.y) <= 3 && abs(s.width - request.frame.width) <= 3 && abs(s.height - request.frame.height) <= 3
}
let ownWindow = unique(windows().filter(matchesFrame),"owned inspection window (frame match)")
_ = AXUIElementPerformAction(ownWindow,kAXRaiseAction as CFString)
// On a chrome:// page the location bar's site chip is also a "Chrome" popup button; the app menu is the toolbar's.
func parentRole(_ element: AXUIElement) -> String { attribute(element,kAXParentAttribute).map { string($0 as! AXUIElement,kAXRoleAttribute) } ?? "" }
let button = unique(descendants(ownWindow) { string($0,kAXRoleAttribute) == "AXPopUpButton" && string($0,kAXDescriptionAttribute) == "Chrome" && parentRole($0) == "AXToolbar" },"Chrome menu")
press(button)
func allMenuItems() -> [AXUIElement] {
    windows().filter { string($0,kAXTitleAttribute).isEmpty }.flatMap { window in
        descendants(window) { string($0,kAXRoleAttribute) == "AXMenuItem" }
    }
}
func label(_ e: AXUIElement) -> String {
    let d = string(e,kAXDescriptionAttribute); return d.isEmpty ? string(e,kAXTitleAttribute) : d
}
func dumpMenus(_ context: String) {
    let labels = allMenuItems().map(label).filter { !$0.isEmpty }
    FileHandle.standardError.write(Data(("MENU[\(context)]: " + labels.joined(separator: " | ") + "\n").utf8))
}
func menuItems(_ description: String) -> [AXUIElement] {
    let want = description.lowercased()
    return allMenuItems().filter { label($0).lowercased() == want }
}
func menuItemsMatching(_ test: (String) -> Bool) -> [AXUIElement] {
    return allMenuItems().filter { test(label($0).lowercased()) }
}
var tabGroupsMenu = menuItems("Tab Groups")
if tabGroupsMenu.isEmpty { tabGroupsMenu = menuItemsMatching { $0 == "tab group" || $0 == "tab groups" || $0.hasPrefix("tab group") } }
if tabGroupsMenu.count != 1 { dumpMenus("after-chrome-menu") }
press(unique(tabGroupsMenu,"Tab Groups menu"))
// Group titles are case-sensitive: "Reddit Post" and "reddit post" are different groups.
var groupItems = allMenuItems().filter { label($0) == " \(request.title) group - Closed" }
if groupItems.isEmpty { groupItems = allMenuItems().filter { label($0).contains(request.title) && label($0).lowercased().contains("closed") } }
if groupItems.isEmpty { dumpMenus("after-tab-groups") }
// Same-titled closed groups are indistinguishable here; Node only allows this when all are approved.
if request.allowDuplicates == true { guard !groupItems.isEmpty else { fail("No closed saved group with that title; no deletion") }; press(groupItems[0]) }
else { press(unique(groupItems,"exact closed saved group")) }
var deleteItems = menuItems("Delete Group")
if deleteItems.isEmpty { deleteItems = menuItemsMatching { $0.hasPrefix("delete group") || $0 == "delete" } }
if deleteItems.count != 1 { dumpMenus("after-group-submenu") }
press(unique(deleteItems,"Delete Group menu item"))
let sheet = unique(descendants(ownWindow) { string($0,kAXRoleAttribute) == "AXSheet" && string($0,kAXTitleAttribute) == "Delete Tab Group?" },"owned Delete Tab Group confirmation")
let confirm = unique(descendants(sheet) { string($0,kAXRoleAttribute) == "AXButton" && string($0,kAXDescriptionAttribute) == "Delete Group" },"Delete Group confirmation button")
// Bind the pending confirmation to this exact AX sheet and control instance.
// Node refreshes GUID, members, unique title and local ownership while this sheet
// is open. A different/replaced sheet or missing identity is never confirmed.
// Chrome ignores dialog buttons pressed right after the dialog appears; a press that early is silently dropped.
Thread.sleep(forTimeInterval:1.5)
FileHandle.standardOutput.write(Data(("READY " + request.nonce + "\n").utf8))
let decision = readLine()
let currentWindows = windows().filter { CFEqual($0,ownWindow) }
let currentSheets = descendants(ownWindow) { string($0,kAXRoleAttribute) == "AXSheet" && string($0,kAXTitleAttribute) == "Delete Tab Group?" }
let sameSheet = currentWindows.count == 1 && currentSheets.count == 1 && CFEqual(currentSheets[0],sheet)
guard decision == "COMMIT " + request.nonce, sameSheet else {
    if sameSheet {
        let cancel = descendants(sheet) { string($0,kAXRoleAttribute) == "AXButton" && string($0,kAXDescriptionAttribute) == "Cancel" }
        if cancel.count == 1 { press(cancel[0]) }
    }
    fail("Group confirmation canceled or exact dialog identity changed")
}
let currentButtons = descendants(sheet) { string($0,kAXRoleAttribute) == "AXButton" && string($0,kAXDescriptionAttribute) == "Delete Group" }
guard currentButtons.count == 1 && CFEqual(currentButtons[0],confirm) else { fail("Exact confirmation control identity changed; no deletion") }
press(confirm)
print("Native Delete Group confirmed")
