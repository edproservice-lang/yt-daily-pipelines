from PIL import Image,ImageDraw,ImageFont,ImageEnhance
import math
im=Image.open('img/s00_1.jpg').convert('RGB').resize((1280,854))
im=im.crop((0,70,1280,790))
im=ImageEnhance.Color(im).enhance(1.2); im=ImageEnhance.Contrast(im).enhance(1.08)
d=ImageDraw.Draw(im)
F=ImageFont.truetype('/usr/share/fonts/truetype/sand-box/google/Anton/Anton-Regular.ttf',118)
def txt(t,y,fill):
    w=d.textlength(t,font=F); x=(1280-w)/2
    d.text((x,y),t,font=F,fill=fill,stroke_width=10,stroke_fill='black')
txt("YOUR DOG",-10,'white')
txt("LEANS ON YOU?",560,(255,221,0))
cx,cy,r=660,350,165
for k in range(12): d.ellipse((cx-r-k,cy-r-k,cx+r+k,cy+r+k),outline=(230,20,20))
x0,y0,x1,y1=1180,560,850,420
d.line((x0,y0,x1,y1),fill=(230,20,20),width=26)
a=math.atan2(y1-y0,x1-x0); L=70
p=[(x1+10*math.cos(a),y1+10*math.sin(a)),(x1-L*math.cos(a-0.5),y1-L*math.sin(a-0.5)),(x1-L*math.cos(a+0.5),y1-L*math.sin(a+0.5))]
d.polygon(p,fill=(230,20,20))
im.save('thumb.jpg',quality=92)
print(im.size)
