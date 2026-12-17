"""End-to-end tests for the Windows EXE or local source server. Run with Python + Playwright."""
import os, sys, math, json, urllib.request, base64, re, shutil
from pathlib import Path
from io import BytesIO
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

def vector_test_pdf():
    # 1000 by 500 pt. Two labels directly above the spectrum, two narrow peaks.
    obj=[b'<< /Type /Catalog /Pages 2 0 R >>',
         b'<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>']
    for n in (7,8,9):
        obj.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1000 500] /Resources << /Font << /F 6 0 R >> >> /Contents {n} 0 R >>'.encode())
    obj.append(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
    for page in [1,2,3]:
        cmds=['0.12 0.12 0.12 RG 0.65 w 50 100 m']
        for i in range(3601):
            x=50+i*.25
            y=100+225/(1+((x-300)/1.75)**2)+158/(1+((x-720)/3)**2)
            y+=sum(60/(1+((x-516-j*9)/2)**2)*(1 if j else 2) for j in (-1,0,1))
            cmds.append(f'{x:g} {y:.3f} l')
        cmds+=['S','0 0 0 rg','BT /F 18 Tf 275 400 Td (7.222) Tj ET','BT /F 18 Tf 695 400 Td (2.556) Tj ET',
               f'BT /F 14 Tf 45 471 Td (ShiftLab    /    Synthetic spectrum    /    {page}) Tj ET']
        if page!=1:
            # Page 2 has only an integral, page 3 has no overlay.
            cmds=[c for c in cmds if '/F 18 Tf' not in c]
        if page==2:
            cmds+=['0 0 0 RG 1.2 w 50 353 m 294 353 l 306 372 l 500 372 l 530 391 l 709 391 l 730 413 l 950 413 l S']
        for i in range(11):
            x=50+90*i
            cmds += [f'{x} 90 m {x} 78 l S BT /F 13 Tf {x-5} 56 Td ({10-i}) Tj ET']
        cmds += ['BT /F 14 Tf 480 28 Td (ppm) Tj ET']
        raw=('\n'.join(cmds)+'\n').encode()
        obj.append(b'<< /Length %d >>\nstream\n'%len(raw)+raw+b'endstream')
    pdf=b'%PDF-1.4\n'
    offsets=[]
    for i,o in enumerate(obj):
        offsets.append(len(pdf))
        pdf+=b'%d 0 obj\n'%(i+1)+o+b'\nendobj\n'
    start=len(pdf)
    pdf+=b'xref\n0 %d\n0000000000 65535 f \n'%(1+len(obj))
    for n in offsets: pdf+=b'%010d 00000 n \n'%n
    return pdf+b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'%(len(obj)+1,start)

def check_raster(post):
    """Independent pixel-level fixtures for cutoff, crossing, colour and axis tilt."""
    w,h=800,440
    img=Image.new('RGB',(w,h),'white')
    d=ImageDraw.Draw(img)
    d.rectangle((0,348,w-1,350),fill='black')
    d.rectangle((200,156,239,350),fill='black')
    # A thin stroke well above zero has amplitude, not just two pixels of thickness.
    d.rectangle((420,132,480,350),fill='white')
    d.line((420,140,480,140),fill='black',width=2)
    d.line((0,385,w-1,385),fill='black',width=3)
    def run_image(source,**cfg):
        f=BytesIO()
        source.save(f,format='PNG')
        args=dict(data=base64.b64encode(f.getvalue()).decode(),pts=[[0,360/h],[1,360/h],[.5,.02]])
        return post('scan-trace',**{**args,**cfg})['y']
    reference=run_image(img)
    assert reference[210]==203.5 and reference[450]==219.5
    step=img.copy()
    q=ImageDraw.Draw(step)
    q.line([(0,80),(221,80),(231,67),(440,67),(460,30),(799,30)],fill='black',width=2)
    assert run_image(step)==reference
    assert run_image(step,traceMode='top')!=reference
    gap=step.copy()
    ImageDraw.Draw(gap).rectangle((210,80,218,154),fill='black')
    assert run_image(gap)==reference  # just one white row at y=155
    joined=gap.copy()
    ImageDraw.Draw(joined).rectangle((210,154,218,155),fill='black')
    assert run_image(joined)[212]>reference[212]+70
    assert run_image(joined,masks=[[.26,50/h,.28,156/h]])==reference
    colored=img.copy()
    ImageDraw.Draw(colored).rectangle((210,60,218,155),fill=(202,16,10))
    assert run_image(colored)[212]>reference[212]+90
    assert run_image(colored,grayOnly=True)==reference
    tilted=img.copy()
    t=ImageDraw.Draw(tilted)
    for x in range(w):
        t.point((x,round(354+24*x/(w-1))+2),fill='black')
    line=run_image(tilted,pts=[[0,354/h],[1,378/h],[.5,.02]])
    for i in range(w):
        assert abs(line[i]-(reference[i]-6+24*i/(w-1)))<1e-6
    print('PASS raster thin lines, one white pixel, touching black, colour filter, masks and tilted baseline')

def run(url):
    data=vector_test_pdf()
    agent=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    key=re.search("token='([^']+)'",agent.open(url).read().decode())[1]
    def post(route,**kw):
        req=urllib.request.Request(url+route,json.dumps(kw).encode(),headers={'Content-Type':'application/json','X-Local-Key':key})
        return json.load(agent.open(req,timeout=60))
    check_raster(post)
    raw=base64.b64encode(data).decode()
    page=post('scan-open',data=raw,page=1)
    asset=page['asset']
    assert page['pages']==3 and page['pdf']
    box=[.26,.12,.35,.40]
    tile=post('render',asset=asset,page=1,box=box,pixels=2100)
    assert tile['pixels'][0]/.09>page['pixels'][0]*4
    print('PASS PDF source crop',page['pixels'],tile['pixels'])
    params=dict(asset=asset,pts=[[.05,.8],[.95,.8],[.5,.08]],threshold=155,page=1)
    masks=[[.26,.13,.35,.25],[.66,.14,.78,.25]]
    before=post('scan-trace',**params,resolution=8192,masks=[],traceMode='top')
    single=post('scan-trace',**params,resolution=8192,masks=masks[:1],traceMode='top')
    def maxima(trace):
        n=trace['points']-1
        return [max(trace['y'][int((x-45-50)*n/900):int((x+45-50)*n/900)])/trace['height']*500 for x in (300,720)]
    assert min(maxima(before))>303 and maxima(single)[0]<235 and maxima(single)[1]>303
    for n in [4096,8192,16384]:
        traced=post('scan-trace',**params,resolution=n,masks=masks)
        assert n==traced['points']
        integral={**params,'page':2}
        auto=post('scan-trace',**integral,resolution=n)
        legacy=post('scan-trace',**integral,resolution=n,traceMode='top')
        clean=post('scan-trace',**{**params,'page':3},resolution=n)
        assert auto['y']==clean['y']
        assert auto['traceMode']=='baseline' and auto['y']==traced['y']
        assert min(maxima(legacy))>245
        print('PASS black integral',n,'legacy vs baseline',maxima(legacy),maxima(auto),'all samples equal',auto['y']==traced['y'])
        m=maxima(traced)
        assert abs(m[0]-225)<3 and abs(m[1]-158)<3,m
        print('PASS masks and peaks',traced['points'],maxima(before),m)
    post('scan-close',asset=asset)
    shot=os.getenv('SHIFTLAB_SHOTS')
    with sync_playwright() as pw:
        browser_path=os.getenv('SHIFTLAB_BROWSER') or shutil.which('chrome') or shutil.which('msedge')
        if not browser_path and sys.platform=='win32':
            for root in ['ProgramFiles','ProgramFiles(x86)']:
                for f in ['Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe']:
                    candidate=Path(os.environ.get(root,''))/f
                    if candidate.is_file():
                        browser_path=str(candidate)
                        break
                if browser_path:break
        browser=pw.chromium.launch(executable_path=browser_path,headless=True,args=['--disable-dev-shm-usage'])
        tab=browser.new_page(viewport={'width':1440,'height':950},device_scale_factor=1)
        tab.set_default_timeout(20000)
        errors=[]
        tab.on('pageerror',lambda err:errors.append(str(err)))
        tab.on('console',lambda m:print(m.text[:240]) if m.type=='error' else None)
        tab.goto(url,wait_until='load')
        tab.locator('#inputs input[type=file]').first.set_input_files({'name':'before-test.pdf','mimeType':'application/pdf','buffer':data})
        tab.wait_for_selector('#dig[open]')
        def shot_page(label):
            if shot:tab.screenshot(path=str(Path(shot)/(label+'.png')))
        def xy(x,y):
            rect=tab.locator('#scan').bounding_box()
            scale=min((rect['width']-20)/1000,(rect['height']-20)/500)
            return (rect['x']+rect['width']/2+scale*(x-500),rect['y']+rect['height']/2+scale*(y-250))
        def drag(x0,y0,x1,y1):
            tab.mouse.move(x0,y0);tab.mouse.down();tab.mouse.move(x1,y1,steps=6);tab.mouse.up()
        def tool(x):
            tab.locator('[data-tool="'+x+'"]').click()
        def ready():
            tab.wait_for_function("()=>!document.getElementById('digOK').disabled")
        def count(n):
            tab.wait_for_function("v=>document.getElementById('maskCount').textContent===String(v)",arg=n)
        def page_go(name,n):
            tab.click('#'+name)
            tab.wait_for_function("n=>+document.getElementById('page').value===n&&!document.querySelector('.scanbody').inert",arg=n)
        try:
            for x,y in [(50,400),(950,400),(500,42)]:tab.mouse.click(*xy(x,y))
            ready()
            assert tab.input_value('#traceMode')=='baseline'
            tab.select_option('#traceMode','top');ready()
            tool('mask')
            drag(*xy(260,66),*xy(350,124)); count(1)
            drag(*xy(780,125),*xy(661,70));count(2);ready()
            tab.select_option('#quality','16384');ready()
            shot_page('fit')
            tool('area')
            drag(*xy(203,30),*xy(392,243))
            tab.wait_for_function("()=>parseFloat(document.getElementById('zoomLabel').textContent)>100")
            tab.click('#bigger')
            tab.wait_for_function("()=>!document.getElementById('renderInfo').textContent")
            tab.wait_for_timeout(150)
            shot_page('detail')
            # Add a mask in a zoomed viewport, then confirm it stays on the same page coordinates.
            tab.keyboard.down('Shift');drag(*xy(510,200),*xy(550,220));tab.keyboard.up('Shift');count(3);ready()
            tool('pan');drag(*xy(500,250),*xy(555,300))
            tab.mouse.move(*xy(410,200));tab.mouse.wheel(0,-100);tab.wait_for_timeout(120)
            tab.click('#fitPage');count(3);tab.click('#maskUndo');count(2)
            tool('mask')
            drag(*xy(430,65),*xy(455,103));count(3)
            drag(*xy(441,75),*xy(490,105));count(3)
            drag(*xy(504,133),*xy(520,152));count(3)
            tab.click('#maskDelete');count(2)
            tab.click('#maskClear');count(0)
            tab.click('#maskUndo');count(2);ready()
            page_go('nextPage',2);count(0)
            assert tab.is_disabled('#digOK')
            assert tab.input_value('#traceMode')=='baseline'
            for x,y in [(50,400),(950,400),(500,42)]:tab.mouse.click(*xy(x,y))
            ready();shot_page('integral')
            page_go('prevPage',1);count(2);ready()
            assert tab.input_value('#traceMode')=='top'
            tab.select_option('#traceMode','baseline');ready()
            tab.check('#grayOnly');ready()
            tab.click('#digOK')
            tab.wait_for_selector('#dig',state='hidden')
            for actual,want in zip(tab.evaluate("()=>files[0].calibration.masks"),masks):
                assert max(abs(x-y) for x,y in zip(actual,want))<.008,(actual,want)
            values=tab.evaluate("()=>{let f=files[0];return [f.x[0],f.x.at(-1),f.x.length,f.calibration.masks.length,Math.max(...f.y)/f.calibration.pageHeightPx*500,f.calibration.page]}")
            assert tab.evaluate("()=>files[0].calibration.traceMode==='baseline' && files[0].calibration.grayOnly")
            print('UI data',values)
            assert values[0]==0 and values[1]==10 and values[2]==16384 and values[3]==2 and abs(values[4]-225)<6 and values[5]==1
            tab.click('#editScan0');tab.wait_for_selector('#dig[open]');count(2);ready()
            assert tab.is_checked('#grayOnly') and tab.input_value('#traceMode')=='baseline'
            tab.set_viewport_size({'width':1170,'height':720})
            tab.wait_for_timeout(200);shot_page('short')
            tab.click('#maskClear');count(0)
            tab.click('#cancelScan')
            tab.wait_for_selector('#dig',state='hidden')
            assert tab.evaluate("()=>files[0].calibration.masks.length")==2
            tab.locator('#inputs input[type=file]').nth(1).set_input_files({'name':'after-test.pdf','mimeType':'application/pdf','buffer':data})
            tab.wait_for_selector('#dig[open]');count(0)
            assert not tab.is_checked('#grayOnly')
            tool('mask');drag(*xy(255,55),*xy(793,125));count(1)
            tool('point')
            for x,y in [(50,400),(950,400),(500,42)]:tab.mouse.click(*xy(x,y))
            ready();tab.click('#digOK')
            tab.click('#run');tab.wait_for_function("()=>!!result && result.image")
            assert tab.evaluate("()=>result.extras.length===0 && !working.some(q=>q.enabled)")
            assert not errors,errors
            print('PASS Windows-compatible browser workflow, masks, zoom, page state, second file and safe analysis')
        except Exception:
            shot_page('error')
            print('Console errors',errors)
            print(tab.locator('#dig').inner_text()[:1100])
            raise
        finally:
            browser.close()

if __name__=='__main__':
    run(sys.argv[1])
