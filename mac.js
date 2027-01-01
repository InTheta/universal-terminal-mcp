// Built-in macOS JavaScript for Automation. Only the bundled program runs.
// User data and the requested command arrive as JSON, never as source code.
ObjC.import("Foundation")
function run() {
    const data = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile
    const req = JSON.parse(ObjC.unwrap($.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding)))
    const term = req.app === "terminal"
    const app = Application(term ? "com.apple.Terminal" : "com.googlecode.iterm2")
    if (!app.running()) throw Error("Application not running")
    const result = []
    const entries = []
    for (const win of app.windows()) {
        const tabs = win.tabs()
        tabs.forEach((tab,index) => {
            const sessions = term ? [tab] : tab.sessions()
            for (const session of sessions) {
                const id = String(win.id())+"-"+String(term ? tab.tty().split("/").pop() : session.id())
                result.push({id,tty:String(session.tty()),window:String(win.id()),tab:index+1})
                if (id===req.id) entries.push(session)
            }
        })
    }
    if (req.op==="list") return JSON.stringify(result)
    if (entries.length!==1) throw Error("Session unavailable")
    const session=entries[0]
    const body=String(term ? session.history() : session.contents()).slice(-60000)
    const busy=term ? Boolean(session.busy()) : !session.isAtShellPrompt()
    if(req.op==="read") return JSON.stringify({body,busy})
    if(req.op!=="write" || busy || req.expected!==body) throw Error("Session changed")
    if(term) app.doScript(req.command,{in:session})
    else session.write({text:req.command,newline:true})
    return JSON.stringify({submitted:true})
}
