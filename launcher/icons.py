import cairocffi as cairo, math
from PIL import Image
import io

def rr(ctx,x,y,w,h,r):
    ctx.new_sub_path()
    ctx.arc(x+w-r,y+r,r,-math.pi/2,0); ctx.arc(x+w-r,y+h-r,r,0,math.pi/2)
    ctx.arc(x+r,y+h-r,r,math.pi/2,math.pi); ctx.arc(x+r,y+r,r,math.pi,1.5*math.pi); ctx.close_path()

def grad(ctx,x0,y0,x1,y1):
    g=cairo.LinearGradient(x0,y0,x1,y1)
    for t,c in [(0,(0.98,0.35,0.15)),(0.5,(0.98,0.78,0.20)),(1,(0.20,0.70,0.95))]:
        g.add_color_stop_rgb(t,*c)
    return g

def text(ctx,s,cx,cy,size,col=(1,1,1)):
    ctx.select_font_face("DejaVu Sans",cairo.FONT_SLANT_NORMAL,cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(size); xb,yb,w,h,_,_=ctx.text_extents(s)
    ctx.move_to(cx-w/2-xb, cy-h/2-yb); ctx.set_source_rgb(*col); ctx.show_text(s)

def app_icon(S):
    surf=cairo.ImageSurface(cairo.FORMAT_ARGB32,S,S); c=cairo.Context(surf); c.scale(S/256,S/256)
    rr(c,8,8,240,240,46); c.set_source_rgb(0.11,0.12,0.14); c.fill()
    # screen with gradient
    rr(c,32,40,192,118,14); c.set_source(grad(c,32,40,224,158)); c.fill()
    # play triangle
    c.move_to(108,70); c.line_to(108,128); c.line_to(156,99); c.close_path(); c.set_source_rgba(1,1,1,0.95); c.fill()
    # timeline
    rr(c,32,176,192,12,6); c.set_source_rgb(0.30,0.32,0.36); c.fill()
    rr(c,32,176,120,12,6); c.set_source_rgb(0.30,0.75,0.42); c.fill()
    c.rectangle(148,168,6,28); c.set_source_rgb(1,1,1); c.fill()
    if S>=32:
        label = "EXRView"
        c.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        c.set_font_size(34); w = c.text_extents(label)[2]
        text(c, label, 128, 222, min(34, 34 * 190 / w), (0.85,0.87,0.9))
    return surf

def file_icon(S):
    surf=cairo.ImageSurface(cairo.FORMAT_ARGB32,S,S); c=cairo.Context(surf); c.scale(S/256,S/256)
    c.move_to(40,12); c.line_to(170,12); c.line_to(216,58); c.line_to(216,244); c.line_to(40,244); c.close_path()
    c.set_source_rgb(0.96,0.96,0.97); c.fill_preserve(); c.set_source_rgb(0.55,0.57,0.6); c.set_line_width(6); c.stroke()
    c.move_to(170,12); c.line_to(170,58); c.line_to(216,58); c.close_path(); c.set_source_rgb(0.8,0.81,0.84); c.fill()
    rr(c,56,84,144,86,10); c.set_source(grad(c,56,84,200,170)); c.fill()
    c.move_to(112,104); c.line_to(112,150); c.line_to(150,127); c.close_path(); c.set_source_rgba(1,1,1,0.95); c.fill()
    rr(c,40,186,176,48,0); c.set_source_rgb(0.12,0.13,0.15); c.fill()
    label = "EXRView"
    c.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    c.set_font_size(40); w = c.text_extents(label)[2]
    text(c, label, 128, 210, min(40, 40 * 160 / w))
    return surf

def to_pil(surf):
    b=io.BytesIO(); surf.write_to_png(b); b.seek(0); return Image.open(b).convert("RGBA")

sizes=[16,24,32,48,64,128,256]
for name,fn in [("app",app_icon),("file",file_icon)]:
    imgs=[to_pil(fn(s)) for s in sizes]
    imgs[-1].save(f"{name}.ico",sizes=[(s,s) for s in sizes],append_images=imgs[:-1])
    imgs[-1].save(f"{name}_256.png")
    # preview strip
prev=Image.new("RGBA",(256*2+48+32+20,260),(40,40,40,255))
prev.paste(Image.open("app_256.png"),(0,0),Image.open("app_256.png"))
prev.paste(Image.open("file_256.png"),(260,0),Image.open("file_256.png"))
sm=to_pil(file_icon(48)); prev.paste(sm,(530,100),sm); sm=to_pil(app_icon(32)); prev.paste(sm,(530,170),sm)
prev.save("preview.png")
