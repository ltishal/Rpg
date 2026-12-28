"""Optional offline UI check from repository root with Chrome and Playwright installed."""

from playwright.sync_api import sync_playwright

import sys

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome", headless=True)
    mobile = "--mobile" in sys.argv
    page = b.new_page(
        viewport={"width": 390, "height": 844}
        if mobile
        else {"width": 1280, "height": 800},
        is_mobile=mobile,
        has_touch=mobile,
    )
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def respond(route):
        url = route.request.url
        if url == "https://game.test/":
            return route.fulfill(
                path="templates/index.html", content_type="text/html; charset=utf-8"
            )
        if url == "https://game.test/static/codex-72.js":
            return route.fulfill(
                path="static/codex-72.js", content_type="text/javascript; charset=utf-8"
            )
        if url == "https://game.test/static/app.js":
            return route.fulfill(
                path="static/app.js", content_type="text/javascript; charset=utf-8"
            )
        if url.startswith("https://game.test/api/"):
            return route.fulfill(
                json={"online": 1, "playing": 0, "limit": 10, "admitted": True}
            )
        route.abort()

    page.route("**/*", respond)
    page.goto("https://game.test/")
    print("startup", errors, flush=True)
    page.evaluate("()=>{modeSelect.value='worker';modeSelect.onchange()}")
    page.click("#menu-btn")
    assert page.locator("#device-mode").is_visible()
    page.click("#menu-btn", force=True)
    page.evaluate("()=>setDrawer(false)")
    page.evaluate("""() => {
 state={world_entities:Array.from({length:500},(_,i)=>({name:i<2?'Алёна':'Страж '+i,id:String(i),kind:'npc',location:'Город'}))};
 messages=Array.from({length:222},(_,i)=>({role:i%2?'assistant':'user',content:'Строка '+i}));
 renderAll(); cacheCheck.checked=true;cacheCheck.onchange();
 }""")
    assert page.locator("#chat .msg").count() == 80
    for i in range(2):
        page.locator("#earlier-history").click(timeout=3000)
    assert page.locator("#chat .msg").count() == 222
    assert page.locator("#chat .msg").first.inner_text().startswith("Строка 0")
    for mode in ("worker", "worker", "eco", "fallback"):
        page.evaluate(
            """mode=>{modeSelect.value=mode==='eco'?'eco':'worker';modeSelect.onchange();
    if(mode==='fallback') window.Worker=class {constructor(){throw Error('disabled')}};
    showWorldCodex()}""",
            mode,
        )
        page.wait_for_selector(".world-entry", timeout=4500)
        label = page.inner_text("#world-summary")
        print(mode, label, flush=True)
        assert ("Фоновый" in label) == (mode == "worker")
        page.click("#world-more")
        page.wait_for_function(
            "document.querySelectorAll('.world-entry').length===60", timeout=3000
        )
        page.click('[data-category="npc"]')
        page.fill("#world-search", "алена")
        page.wait_for_function(
            "document.querySelectorAll('.world-entry').length===2", timeout=3000
        )
        assert "тёзок" in page.inner_text("#world-records")
        if mode == "worker":
            n = page.evaluate(
                """async()=>await new Promise(r=>{const o=indexedDB.open('rpg-codex-v1');o.onsuccess=()=>{let db=o.result;let a=db.transaction('index').objectStore('index').count();a.onsuccess=()=>{db.close();r(a.result)}}})"""
            )
            assert n == 1
        page.click("#world-close")
    page.evaluate(
        "()=>{state.notes=Array.from({length:95},(_,i)=>({id:String(i),type:'note',title:'Тема',content:String(i)}));doNotes()}"
    )
    assert page.locator(".note-card").count() == 40
    page.click("#more-notes")
    assert page.locator(".note-card").count() == 80
    page.click("#more-notes")
    assert page.locator(".note-card").count() == 95
    page.evaluate("""async()=>{
  useParty({id:'aa',revision:4,messages:[{role:'user',content:'A'}],state:{}});
  let calls=0;
  partyRequest=async (url,body)=>{
    if(url==='/api/state'){
     if(body.history_count!==1)throw Error('cursor');
     return {id:'aa',revision:5,history_base:4,history_count:calls++?999:1,appended:[{role:'user',content:'B'},{role:'assistant',content:'C'}],state:{}};
    }
    return {id:'aa',revision:5,messages:[{content:'reload'}],state:{}};
  };
  if((await commitSnapshot('id')).messages.map(m=>m.content).join('')!=='ABC')throw Error('merge');
  if((await commitSnapshot('id')).messages[0].content!=='reload')throw Error('reload');
 }""")
    assert not errors, errors
    page.evaluate(
        "()=>{modeSelect.value='eco';modeSelect.onchange();messages=Array.from({length:200},()=>({role:'user',content:'123'}));renderAll()}"
    )
    assert page.locator("#chat .msg").count() == 40
    print("Browser PASS")
    b.close()
