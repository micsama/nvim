import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

struct SampleSource: CandidateSource {
    func candidates(for input: Composition) -> [Choice] {
        ["时间","实践","事件","世间","时艰"].enumerated().map { Choice(id:$0.offset,text:$0.element,consumed:4) }
    }
}
@MainActor final class SkinView: CandidateView {
    let ctx: CGContext
    let style: Skin
    init(_ ctx:CGContext,_ style:Skin) { self.ctx=ctx; self.style=style }
    func render(_ choices:[Choice],selected:Int) {
        if !choices.isEmpty { drawStrip(ctx,choices,selected,style) }
    }
}
@main struct Preview {
    @MainActor static func main() {
        let ctx=CGContext(data:nil,width:1080,height:540,bitsPerComponent:8,bytesPerRow:0,space:CGColorSpaceCreateDeviceRGB(),bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
        ctx.scaleBy(x:2,y:2)
        let skins=Skin.examples
        let s=CompositionSession(SampleSource(), view:SkinView(ctx,skins[0]))
        for (i,style) in skins.enumerated() {
            ctx.saveGState()
            ctx.translateBy(x:0,y:CGFloat((2-i)*90))
            ctx.setFillColor(rgb(style.canvas));ctx.fill(CGRect(x:0,y:0,width:540,height:90))
            label(ctx,style.name,26,40,14,style.text,true)
            ctx.translateBy(x:88,y:23)
            if i==0 { s.compose("uijm",left:"") } else { s.replaceView(SkinView(ctx,style)) }
            ctx.restoreGState()
        }
        let url=URL(fileURLWithPath:"results/skins.png") as CFURL
        let out=CGImageDestinationCreateWithURL(url,UTType.png.identifier as CFString,1,nil)!
        CGImageDestinationAddImage(out,ctx.makeImage()!,nil)
        precondition(CGImageDestinationFinalize(out))
    }
}
