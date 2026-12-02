#!/usr/bin/env python3
"""Compare a Painter reference screenshot with an Atlas/Blender capture.

Creates a half-opacity overlay, a difference heatmap, and numeric mismatch
scores for a regular grid. Pillow is the only dependency.
"""
from __future__ import annotations
import argparse, csv, json
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageStat

RESAMPLE = Image.Resampling.LANCZOS

def prepare_candidate(image, size, fit):
    image=image.convert("RGB"); width,height=size
    if fit=="stretch":
        resized=image.resize(size,RESAMPLE); valid=Image.new("L",size,255)
        return resized,valid,(width/image.width,height/image.height)
    scale=min(width/image.width,height/image.height)
    new_size=(max(1,round(image.width*scale)),max(1,round(image.height*scale)))
    resized=image.resize(new_size,RESAMPLE)
    left,top=(width-new_size[0])//2,(height-new_size[1])//2
    canvas=Image.new("RGB",size,(0,0,0)); canvas.paste(resized,(left,top))
    valid=Image.new("L",size,0)
    ImageDraw.Draw(valid).rectangle((left,top,left+new_size[0]-1,top+new_size[1]-1),fill=255)
    return canvas,valid,(scale,scale)

def compare(reference,candidate,out_dir,columns,rows,threshold,fit):
    ref=Image.open(reference).convert("RGB"); raw=Image.open(candidate); candidate_size=raw.size
    actual,valid,scale=prepare_candidate(raw,ref.size,fit)
    diff=ImageChops.difference(ref,actual)
    max_channel=ImageChops.lighter(ImageChops.lighter(diff.getchannel("R"),diff.getchannel("G")),diff.getchannel("B"))
    mismatch=ImageChops.multiply(max_channel.point(lambda value:255 if value>threshold else 0),valid)
    valid_pixels=valid.histogram()[255]
    mismatch_count=sum(mismatch.histogram()[1:])
    diff_hist=ImageChops.multiply(max_channel,valid).histogram()
    diff_total=sum(value*count for value,count in enumerate(diff_hist))
    agreement=1.0-mismatch_count/max(1,valid_pixels)
    mean_abs=diff_total/max(1,valid_pixels)
    out_dir.mkdir(parents=True,exist_ok=True)
    Image.blend(ref,actual,0.5).save(out_dir/"overlay.png")
    heat=Image.merge("RGB",(max_channel,Image.new("L",ref.size,0),mismatch))
    heat.putalpha(valid); heat.save(out_dir/"difference_heatmap.png")
    Image.merge("RGBA",(mismatch,mismatch,mismatch,valid)).save(out_dir/"mismatch_mask.png")
    regions=[]
    for row in range(rows):
        y0,y1=round(row*ref.height/rows),round((row+1)*ref.height/rows)
        for col in range(columns):
            x0,x1=round(col*ref.width/columns),round((col+1)*ref.width/columns)
            box=(x0,y0,x1,y1)
            valid_count=valid.crop(box).histogram()[255]
            bad_count=sum(mismatch.crop(box).histogram()[1:])
            h=ImageChops.multiply(max_channel.crop(box),valid.crop(box)).histogram()
            error_sum=sum(v*n for v,n in enumerate(h))
            regions.append({"row":row+1,"column":col+1,"box":[x0,y0,x1,y1],
                "valid_pixels":valid_count,"mismatch_ratio":bad_count/max(1,valid_count),
                "mean_max_channel_error":error_sum/max(1,valid_count)})
    grid=Image.blend(ref,actual,0.5); draw=ImageDraw.Draw(grid)
    for col in range(1,columns):
        x=round(col*ref.width/columns); draw.line((x,0,x,ref.height),fill=(255,220,0),width=2)
    for row in range(1,rows):
        y=round(row*ref.height/rows); draw.line((0,y,ref.width,y),fill=(255,220,0),width=2)
    grid.save(out_dir/"overlay_grid.png")
    report={"reference":str(reference.resolve()),"candidate":str(candidate.resolve()),
        "reference_size":list(ref.size),"candidate_size":list(candidate_size),"fit":fit,
        "candidate_scale":[round(v,6) for v in scale],
        "valid_pixel_ratio":round(valid_pixels/(ref.width*ref.height),6),
        "channel_threshold":threshold,"pixel_agreement":round(agreement,6),
        "mean_max_channel_error_0_255":round(mean_abs,4),
        "grid":{"columns":columns,"rows":rows},
        "regions_sorted_worst_first":sorted(regions,key=lambda item:item["mismatch_ratio"],reverse=True),
        "outputs":["overlay.png","overlay_grid.png","difference_heatmap.png","mismatch_mask.png","report.json","regions.csv","report.md"]}
    (out_dir/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    with (out_dir/"regions.csv").open("w",newline="",encoding="utf-8-sig") as stream:
        writer=csv.DictWriter(stream,fieldnames=["row","column","box","valid_pixels","mismatch_ratio","mean_max_channel_error"])
        writer.writeheader(); writer.writerows(regions)
    (out_dir/"report.md").write_text(
        "# Painter UI screenshot comparison\n\n"
        f"- Pixel agreement (threshold {threshold}/255): **{agreement:.2%}**\n"
        f"- Mean max-channel error: **{mean_abs:.2f}/255**\n"
        f"- Reference: {ref.width} x {ref.height}; candidate: {candidate_size[0]} x {candidate_size[1]}\n"
        f"- Fit mode: {fit}; compared canvas coverage: **{valid_pixels/(ref.width*ref.height):.2%}**\n"
        f"- Grid: {columns} columns x {rows} rows. See regions.csv for the largest mismatches.\n\n"
        "Scores quantify pixel differences; they do not certify functional or semantic equivalence. "
        "Review overlay and heatmap, and capture both applications at the same UI state for a meaningful comparison.\n",encoding="utf-8")
    return report

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference",required=True,type=Path,help="Painter reference PNG")
    parser.add_argument("--candidate",required=True,type=Path,help="Atlas/Blender screenshot PNG")
    parser.add_argument("--out",required=True,type=Path,help="Dedicated report directory")
    parser.add_argument("--columns",type=int,default=8)
    parser.add_argument("--rows",type=int,default=5)
    parser.add_argument("--threshold",type=int,default=24,help="Per-pixel RGB error tolerance (0-255)")
    parser.add_argument("--fit",choices=("contain","stretch"),default="contain")
    args=parser.parse_args()
    if args.columns<1 or args.rows<1 or not 0<=args.threshold<=255:
        parser.error("grid dimensions must be positive and threshold must be 0-255")
    report=compare(args.reference,args.candidate,args.out,args.columns,args.rows,args.threshold,args.fit)
    print(json.dumps({k:report[k] for k in ("pixel_agreement","mean_max_channel_error_0_255","reference_size","candidate_size","valid_pixel_ratio","outputs")},indent=2))
if __name__=="__main__": main()


