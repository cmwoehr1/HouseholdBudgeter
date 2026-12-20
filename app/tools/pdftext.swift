// Prints the text of a PDF, page by page. Built with: swiftc -O tools/pdftext.swift -o tools/pdftext
import Foundation
import PDFKit

guard CommandLine.arguments.count > 1, let doc = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[1])) else {
    FileHandle.standardError.write("Couldn't open that PDF.\n".data(using: .utf8)!)
    exit(1)
}
for i in 0..<doc.pageCount {
    print(doc.page(at: i)?.string ?? "")
}
