import SwiftUI
import WidgetKit

struct Entry: TimelineEntry {
    var date = Date()
    var text: String = "Open Harbor to check"
}
struct Provider: TimelineProvider {
    func placeholder(in context: Context) -> Entry { Entry() }
    func current() -> Entry {
        Entry(text: UserDefaults(suiteName: "group.local.harbor.monitor")?.string(forKey: "summary") ?? "Open Harbor to check")
    }
    func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) { completion(current()) }
    func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
        completion(Timeline(entries: [current()], policy: .never))
    }
}
@main
struct HarborStatus: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "HarborStatus", provider: Provider()) { entry in
            let view = VStack(alignment: .leading, spacing: 8) {
                Text("Harbor").font(.headline).foregroundColor(.mint)
                Text(entry.text).font(.caption).privacySensitive()
            }
            if #available(iOS 17.0, *) {
                view.containerBackground(.fill.tertiary, for: .widget)
            } else { view.padding() }
        }.configurationDisplayName("Harbor").description("Last server check").supportedFamilies([.systemSmall,.systemMedium])
    }
}
