import Foundation
import Accelerate
struct Index: Decodable { let chars: [String:Int]; let codes: [String:Int] }
func read<T>(_ name: String, _ type: T.Type) throws -> [T] {
    let data = try Data(contentsOf: URL(fileURLWithPath: "models/live/" + name))
    return data.withUnsafeBytes { Array($0.bindMemory(to: T.self)) }
}
let map = try JSONDecoder().decode(Index.self, from: Data(contentsOf: URL(fileURLWithPath:"models/live/native-map.json")))
let names = Dictionary(uniqueKeysWithValues: map.chars.map { ($1,$0) })
let weights = try read("weights.bin", Float.self)
let n = map.chars.count+2, k = map.codes.count+2, width=96
let key = n*32, wl = key+k*32, wk = wl+256*96, bias = wk+128*96, output = bias+96
let cand = output+n*96, choices=(weights.count-cand)/(k*2), prior=cand+k*choices
precondition(prior+k*choices==weights.count)
func rank(_ ids: [Int], _ code: Int) -> [(Int,Float)] {
    var hidden = Array(weights[bias..<output])
    var input = [Float]()
    input.reserveCapacity(384)
    for c in ids { input.append(contentsOf: weights[c*32..<(c+1)*32]) }
    for c in [code,0,0,0] { input.append(contentsOf: weights[key+c*32..<key+(c+1)*32]) }
    precondition(input.count==384)
    weights.withUnsafeBufferPointer { w in
        cblas_sgemv(CblasRowMajor,CblasTrans,384,96,1,w.baseAddress!+wl,96,input,1,1,&hidden,1)
    }
    var cnt:Int32=96
    var h=[Float](repeating:0,count:96)
    vvtanhf(&h,hidden,&cnt)
    var scores=[(Int,Float)]()
    weights.withUnsafeBufferPointer { w in
        for j in (code*choices)..<((code+1)*choices) {
            let c=Int(weights[cand+j])
            if c==0 { break }
            let score=cblas_sdot(96,h,1,w.baseAddress!+output+c*96,1)+weights[prior+j]
            scores.append((j%choices,score))
        }
    }
    return scores.sorted { $0.1 > $1.1 }
}
func show(_ left:String,_ keys:String) {
    guard let code=map.codes[keys] else { print("训练集未出现此码");return }
    let ids=Array(([Int](repeating:0,count:8)+left.map { map.chars[String($0)] ?? 1 }).suffix(8))
    let list=rank(ids,code).prefix(5).map { names[Int(weights[cand+code*choices+$0.0])]! }
    print(left+"["+keys+"]",list.joined(separator:"  "))
}
if CommandLine.arguments.count==3 {
    show(CommandLine.arguments[1],CommandLine.arguments[2])
} else {
    for s in ["如","通","用引号包"] { show(s,"go") }
    for s in ["开","我们可以尝","这","表示方"] { show(s,"ui") }
    let tests=try read("verify.bin",Int32.self)
    var times=[Double](),matched=0
    for i in stride(from:0,to:tests.count,by:10) {
        let ids=tests[i..<i+8].map(Int.init), code=Int(tests[i+8])
        let start=DispatchTime.now().uptimeNanoseconds
        let value=rank(ids,code)[0].0
        times.append(Double(DispatchTime.now().uptimeNanoseconds-start)/1e6)
        if value==Int(tests[i+9]) { matched+=1 }
    }
    times.sort()
    print("Swift vs NumPy",matched,"/",times.count,"p50 p95 p99 (ms)",[50,95,99].map { times[times.count*$0/100] })
    precondition(matched==times.count)
}
