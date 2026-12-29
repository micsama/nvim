// Built-ins only. No project files or user data.
const builtins=[Array,ArrayBuffer,String,Boolean,Date,Function,Number,Object,Promise,Map,Set,Math,JSON,RegExp,BigInt,Symbol,Error,Proxy,Reflect,WeakSet,WeakMap,Int32Array,Float32Array,Uint8Array,DataView,Intl]
const words=new Set("break case catch class const continue debugger default delete do else export extends false finally for function if import in instanceof let new null return super switch this throw true try typeof var void while with yield async await from as of undefined NaN Infinity JavaScript ECMAScript".toLowerCase().split(" "))
for (const obj of builtins){
    for(const name of [obj.name,...Object.getOwnPropertyNames(obj),...Object.getOwnPropertyNames(obj.prototype||{})]){
        if(name&&/^[a-z]+$/i.test(name)) words.add(name.toLowerCase())
    }
}
console.log(Array.from(words).sort().join("\n"))
