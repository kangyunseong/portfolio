"""Run original stable association on generated frames, masks and event labels."""
from pathlib import Path
import contextlib
import io
import json
import sys
import tempfile
import cv2
import numpy as np
from PIL import Image

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'src'))
from associate_ids_stable import run_association_stable

with tempfile.TemporaryDirectory(prefix='mot-synthetic-') as tmp:
    work=Path(tmp);frames=work/'frames';masks=work/'masks';out=work/'output'
    frames.mkdir();masks.mkdir()
    rows=[]
    states=['separated','approaching','near_touch','merged','merged','splitting','recovered','separated','separated','separated','separated','separated']
    centers=[(180,440),(230,390),(285,325),(305,305),(305,305),(285,325),(260,350),(235,375),(210,400),(190,420),(180,430),(170,440)]
    for i,(state,(left,right)) in enumerate(zip(states,centers),1):
        image=np.full((360,640,3),36,np.uint8)
        boxes=[(left,125,left+18,245),(right,125,right+18,245)]
        if state=='merged':boxes=[(295,125,333,245)]
        for j,(x1,y1,x2,y2) in enumerate(boxes,1):
            cv2.rectangle(image,(x1,y1),(x2,y2),(180,180,180),-1)
            mask=np.zeros((360,640),np.uint8);cv2.rectangle(mask,(x1,y1),(x2,y2),255,-1)
            cv2.imwrite(str(masks/f'frame_{i:06}_mask{j:02}_s0.99.png'),mask)
        cv2.putText(image,'SYNTHETIC INPUT / NOT SAM3 INFERENCE',(12,330),cv2.FONT_HERSHEY_SIMPLEX,.55,(255,255,255),1)
        name=f'frame_{i:06}.png';cv2.imwrite(str(frames/name),image)
        rows.append({'filename':name,'frame_idx':i,'keyframe_index':i,'state':state,'num_objects':len(boxes)})
    meta=work/'meta.json';meta.write_text(json.dumps({'sam_keyframes':rows}),encoding='utf-8')
    with contextlib.redirect_stdout(io.StringIO()):
        path=run_association_stable(frames,masks,out,keyframes_meta=meta,export_overlays=False)
    data=json.loads(path.read_text(encoding='utf-8'))
    assert len(data['frames'])==12
    assert data['validation']['group_track_frames']>=2
    assert data['validation']['associated_overlay_frames']==12
    result={'kind':'synthetic public-code reproduction','scope':'original ID-association code; generated rectangles, masks and hand-authored states; not SAM3 inference or research accuracy measurement','validation':data['validation'],'frames':data['frames']}
    (HERE/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    images=[Image.open(f).convert('RGB') for f in sorted((out/'associated_overlay_frames').glob('kf_*.png'))]
    assert len(images)==12
    images[0].save(HERE/'association-demo.gif',save_all=True,append_images=images[1:],duration=500,loop=0)
    sheet=Image.new('RGB',(1280,720),'white')
    for j,i in enumerate([0,2,3,8]):sheet.paste(images[i],((j%2)*640,(j//2)*360))
    sheet.save(HERE/'association-result.png')
print('mot: 12 frames processed; synthetic association outputs saved')
