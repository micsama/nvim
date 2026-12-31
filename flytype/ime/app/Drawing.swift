import AppKit
import CoreGraphics
import CoreText
import Foundation

func rgb(_ value: Int) -> CGColor {
    CGColor(red:CGFloat((value>>16)&255)/255, green:CGFloat((value>>8)&255)/255,
            blue:CGFloat(value&255)/255, alpha:1)
}
func paint(_ value: Int, _ alpha: CGFloat = 1) -> NSColor {
    (NSColor(cgColor:rgb(value)) ?? .labelColor).withAlphaComponent(alpha)
}
// The same components in Display P3 are more vivid on a wide-gamut screen.
func vivid(_ value: Int, _ alpha: CGFloat = 1) -> CGColor {
    NSColor(displayP3Red:CGFloat((value>>16)&255)/255, green:CGFloat((value>>8)&255)/255,
            blue:CGFloat(value&255)/255, alpha:alpha).cgColor
}
func mix(_ a: Int, _ b: Int, _ t: CGFloat) -> Int {
    [16,8,0].reduce(0) { out, shift in
        let x = CGFloat((a>>shift)&255), y = CGFloat((b>>shift)&255)
        return out | (Int((x+(y-x)*t).rounded())<<shift)
    }
}
func hex(_ color: NSColor) -> Int {
    guard let c = color.usingColorSpace(.sRGB) else { return 0 }
    return [c.redComponent, c.greenComponent, c.blueComponent].reduce(0) {
        ($0<<8) | Int((min(1,max(0,$1))*255).rounded())
    }
}
func isDark(_ value: Int) -> Bool {
    let r = Double((value>>16)&255), g = Double((value>>8)&255), b = Double(value&255)
    return 0.299*r+0.587*g+0.114*b < 128
}
struct Skin: Equatable {
    let name: String
    let bg, border, text, muted, selection, active, canvas: Int
    var dark: Bool { isDark(bg) }
    // Numbers and arrows sit directly on glass, where plain muted text washes out.
    var faint: Int { mix(muted,text,0.7) }
    // White, gray and black themes have no hue worth spreading.
    var neutral: Bool {
        let c = [16,8,0].map { (selection>>$0)&255 }
        return (c.max() ?? 0)-(c.min() ?? 0) < 24
    }
    // Shade away from the label color, so the gradient never lowers its contrast.
    var shade: Int { isDark(active) ? mix(selection,0xFFFFFF,0.22) : mix(selection,0x000000,0.14) }
    static let examples = [
        Skin(name:"晴蓝",bg:0xFFFFFF,border:0xD6DCE6,text:0x1A202A,muted:0x727D8C,selection:0x086CEF,active:0xFFFFFF,canvas:0xEEF2F7),
        Skin(name:"夜墨",bg:0x24252C,border:0x40414C,text:0xF1F1F5,muted:0xAAAABA,selection:0xC0B5FA,active:0x231E43,canvas:0x16171D)
    ]
}
/// Shaped text, reused between keys and by both text passes. The color comes from the context.
enum TextLines {
    private struct Key: Hashable { let text:String; let font:ObjectIdentifier }
    private static var lines:[Key:CTLine]=[:]
    // The caller keeps the font alive, so its identity stays unique.
    static func draw(_ ctx:CGContext,_ text:String,_ font:NSFont,_ x:CGFloat,_ y:CGFloat,_ color:Int) {
        let key=Key(text:text,font:ObjectIdentifier(font))
        let line:CTLine
        if let known=lines[key] { line=known } else {
            line=CTLineCreateWithAttributedString(NSAttributedString(string:text,attributes:[
                .font:font,NSAttributedString.Key(kCTForegroundColorFromContextAttributeName as String):true]))
            if lines.count>=1024 { lines.removeAll(keepingCapacity:true) }
            lines[key]=line
        }
        ctx.setFillColor(rgb(color))
        ctx.textMatrix = .identity
        ctx.textPosition=CGPoint(x:x,y:y)
        CTLineDraw(line,ctx)
    }
}
func label(_ ctx:CGContext,_ text:String,_ x:CGFloat,_ y:CGFloat,_ point:CGFloat,_ color:Int,_ bold:Bool=false) {
    let font = CTFontCreateWithName((bold ? "PingFangSC-Medium" : "PingFangSC-Regular") as CFString,point,nil)
    let attributes = [NSAttributedString.Key(kCTFontAttributeName as String):font,NSAttributedString.Key(kCTForegroundColorAttributeName as String):rgb(color)] as [NSAttributedString.Key:Any]
    let line=CTLineCreateWithAttributedString(NSAttributedString(string:text,attributes:attributes))
    ctx.textPosition=CGPoint(x:x,y:y)
    CTLineDraw(line,ctx)
}
// Height of the middle of the drawn shape above the baseline. Font line boxes are not centered on it.
func inkMiddle(_ text:String,_ font:NSFont) -> CGFloat {
    let line=CTLineCreateWithAttributedString(NSAttributedString(string:text,attributes:[.font:font]))
    return CTLineGetBoundsWithOptions(line,.useGlyphPathBounds).midY
}
func pill(_ ctx:CGContext, _ rect:CGRect, _ r:CGFloat, _ color:Int) {
    ctx.addPath(CGPath(roundedRect:rect,cornerWidth:r,cornerHeight:r,transform:nil))
    ctx.setFillColor(rgb(color));ctx.fillPath()
}
