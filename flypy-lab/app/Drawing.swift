import CoreGraphics
import CoreText
import Foundation

func rgb(_ value: Int) -> CGColor {
    CGColor(red:CGFloat((value>>16)&255)/255, green:CGFloat((value>>8)&255)/255,
            blue:CGFloat(value&255)/255, alpha:1)
}
struct Skin {
    let name: String
    let bg, border, text, muted, selection, active, canvas: Int
    static let examples = [
        Skin(name:"晴蓝",bg:0xFFFFFF,border:0xD6DCE6,text:0x1A202A,muted:0x727D8C,selection:0x086CEF,active:0xFFFFFF,canvas:0xEEF2F7),
        Skin(name:"青瓷",bg:0xFAFCF8,border:0xCDDCD4,text:0x1A3730,muted:0x62786F,selection:0xCAEDDF,active:0x095445,canvas:0xE1EBE5),
        Skin(name:"夜墨",bg:0x24252C,border:0x40414C,text:0xF1F1F5,muted:0xAAAABA,selection:0xC0B5FA,active:0x231E43,canvas:0x16171D)
    ]
}
func label(_ ctx:CGContext,_ text:String,_ x:CGFloat,_ y:CGFloat,_ point:CGFloat,_ color:Int,_ bold:Bool=false) {
    let font = CTFontCreateWithName((bold ? "PingFangSC-Medium" : "PingFangSC-Regular") as CFString,point,nil)
    let attributes = [NSAttributedString.Key(kCTFontAttributeName as String):font,NSAttributedString.Key(kCTForegroundColorAttributeName as String):rgb(color)] as [NSAttributedString.Key:Any]
    let line=CTLineCreateWithAttributedString(NSAttributedString(string:text,attributes:attributes))
    ctx.textPosition=CGPoint(x:x,y:y)
    CTLineDraw(line,ctx)
}
func pill(_ ctx:CGContext, _ rect:CGRect, _ r:CGFloat, _ color:Int) {
    ctx.addPath(CGPath(roundedRect:rect,cornerWidth:r,cornerHeight:r,transform:nil))
    ctx.setFillColor(rgb(color));ctx.fillPath()
}
