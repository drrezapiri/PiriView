"""Compose explanatory figures and lossless details for the portrait manual."""
from pathlib import Path
import os
import sys
from PIL import Image, ImageDraw, ImageFont

BASE = Path(os.environ.get("MANUAL_FONTS", "/usr/share/fonts/truetype/dejavu"))
NAVY, SEA, PALE = "#0B2137", "#007375", "#EAF5F6"


def font(size, bold=False):
    return ImageFont.truetype(str(BASE / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")), size)


def flow(rows):
    im = Image.new("RGB", (1100, len(rows)*108), "white")
    d = ImageDraw.Draw(im)
    for i, row in enumerate(rows):
        y = 108*i
        if i:
            d.line((166, y-24, 166, y-6), fill=SEA, width=5)
            d.polygon([(155, y-12), (177, y-12), (166, y)], fill=SEA)
        d.rounded_rectangle((1, y+1, 1098, y+83), radius=9, fill=PALE)
        d.rounded_rectangle((1, y+1, 334, y+83), radius=9, fill=NAVY if i % 2 == 0 else SEA)
        d.text((168, y+41), row[0], font=font(24, True), fill="white", anchor="mm")
        for j, text in enumerate(row[1:]):
            d.text((360, y+12+32*j), text, font=font(23, j == 0), fill=NAVY)
    return im.crop((0, 0, im.width, im.height-21))


FLOWS = {
    "architecture": [
        ("PiriView", "Choose data, roles and a task", "Viewer • Batch Workspace • AI Experiment"),
        ("Job owner", "Record the request and track progress", "Local runtime • training service • model registry"),
        ("Local nnU-Net", "Run the selected operation in its environment", "Python • nnU-Net v2 • PyTorch • CPU or CUDA"),
        ("Researcher", "Review before using the output", "Fold results • model package • proposed masks")],
    "local": [
        ("Source storage", "Images and corrected reference masks", "Saved Batch cases → published portable Dataset"),
        ("Experiment", "Configuration beside the Dataset", "Case groups • targets • split • training settings"),
        ("Training workspace", "Raw copies → preprocessed arrays → fold results", "Keep plans, logs and checkpoints for recovery"),
        ("Model library", "Transfer or register a deployment copy", "Pinned model identity and selected weights"),
        ("New study", "Compatible source → local prediction worker", "Review masks → accept → save and measure")],
}

# Coordinates are for the unscaled Qt captures. Each detail retains source pixels.
DETAILS = {
    'buttons': ('engines', (6, 335, 828, 413)),
    'destination': ('cpu', (14, 375, 818, 492)),
    'diagnosis': ('details', (10, 524, 856, 744)),
    'interpreter': ('technical', (10, 265, 852, 520)),
}
MARKS = {'engines': [(570, 92), (666, 230), (782, 398), (395, 400)]}


FLOWS.update({
    'prepare': [('Batch', 'Roles and a saved checkpoint per case', 'Original image + reviewed native reference'),
                ('Portable Dataset', 'Publish only the development cohort', 'Inspect the pinned contents and group identities'),
                ('Experiment', 'Select Input and Target variables', 'Save the task and assign subjects to partitions'),
                ('Local nnU-Net', 'Convert, plan and preprocess', 'Keep the manifest, plan and derived arrays together')],
    'training': [('Define', 'Dataset → task → partition', 'Keep external test subjects out of development'),
                 ('Prepare', 'Discover plans and choose representation', 'Match the reusable data to the saved settings'),
                 ('Fit each fold', 'Train on patches and monitor held-back cases', 'Keep logs and owned checkpoints for each fold'),
                 ('Select', 'Compare matching validation outputs', 'Specify deployment folds and cleanup before testing')],
    'models': [('Training records', 'Fold files, settings and history', 'Keep the complete workspace for continuation'),
               ('Model candidate', 'Choose completed folds and processing', 'Complete registry • review what travels'),
               ('Portable folder', 'model.json plus declared artifacts', 'Transfer the entire folder as a unit'),
               ('Local library', 'Import, verify and enable for a profile', 'Recheck preparation on the intended device')],
    'predict': [('Original CT', 'Check source identity, HU and geometry', 'Choose model or workflow and device'),
                ('Worker', 'Preprocess → predict patches → combine', 'Restore the source grid and apply saved processing'),
                ('Pending result', 'Inspect each output and its coverage', 'Discard or accept as new segmentations'),
                ('Saved work', 'Keep raw and corrected maps distinct', 'Save the case or project, then export')],
    'pipeline': [('One CT volume', 'Route the same original to two inputs', 'Send it to the locator and the plane selector'),
                 ('Model A • 3D', 'Produce a labelled volume', 'Send its labels to the selector alongside the CT'),
                 ('Select plane', 'Resolve one target and one slice rule', 'Pass the corresponding CT plane to the next model'),
                 ('Model B • 2D', 'Predict labels on the selected plane', 'Declare the masks to retain and the plane to record')],
    'archive': [('Design', 'Freeze membership and label definitions', 'Save the assigned subjects for every partition'),
                ('Fit', 'Preserve the exact inputs and settings', 'Archive fold outputs, logs and deployment choices'),
                ('Apply', 'Pin models, workflow, runtime and corrections', 'Keep case identities, failed runs and missing targets'),
                ('Report', 'Export the frozen comparisons', 'Retain units, tolerances, denominators and methods')]
})
DETAILS.update({
    'partvalues': ('partition',(10,10,867,260)),
    'assignments': ('custom',(10,258,867,724)),
    'norm': ('normalize',(8,316,1030,494)),
    'inputmap': ('applied',(8,65,1031,495)),
    'settings': ('train',(11,75,987,503)),
    'epochs': ('parameters',(0,0,955,113)),
    'planner': ('parameters',(0,152,955,429)),
    'runfolds': ('plan',(8,280,980,575)),
    'logbar': ('plan',(8,575,980,731)),
    'resulttable': ('result',(8,68,985,211)),
    'deploy': ('candidate',(11,223,986,425)),
    'saver': ('candidate',(10,451,986,620)),
    'search': ('library',(9,4,1000,90)),
    'workbar': ('library',(9,657,1000,816)),
    'wiring': ('library',(7,481,1001,718)),
    'config': ('revision',(14,49,725,236)),
    'batchinput': ('batch',(10,5,985,162)),
    'batchtrust': ('batch',(10,298,985,472)),
    'batchoutput': ('batch',(8,774,985,847)),
    'bookmarks': ('tab1',(8,682,1033,811)),
    'detailscard': ('card1',(10,15,848,248)),
    'actions': ('card2',(8,614,850,748)),
    'augnav': ('augment',(11,73,968,339)),
    'postedit': ('postmore',(9,396,815,675)),
})
MARKS.update({'dataset': [(916,27),(755,157),(893,595),(841,688)]})


def lessons(out):
    import numpy as np
    from scipy import ndimage
    from ai_case import subject
    image, labels = subject(1)
    x = image[:, :, 11].T.astype(float)
    masks = labels[:, :, 11].T
    im = Image.new("RGB",(1110,424),"white")
    d = ImageDraw.Draw(im)
    for i, (name, a, lab) in enumerate((
        ('Original', x, masks),
        ('Rotate 15°', ndimage.rotate(x, 15, reshape=False, order=1, cval=-160),
         ndimage.rotate(masks, 15, reshape=False, order=0)),
        ('Gaussian blur', ndimage.gaussian_filter(x, 1.2), masks))):
        y = np.clip((a+170)*.72, 0, 255)
        rgb = np.repeat(y[:,:,None],3,axis=2)
        edge = (lab>0) & ~ndimage.binary_erosion(lab>0)
        rgb[edge & (lab==1)] = [25,221,195]
        rgb[edge & (lab==2)] = [255,163,43]
        im.paste(Image.fromarray(rgb.astype('uint8')).resize((350,350),0), (i*370+10,58))
        d.text((i*370+184,26),name,font=font(27, True),fill=NAVY,anchor="mm")
    im.save(out/'a-transform.png')
    im=Image.new("RGB",(1100,503),"white")
    d=ImageDraw.Draw(im)
    d.text((30,15),'50 development subjects',font=font(30,True),fill=NAVY)
    d.text((851,20),'10 held out',font=font(26,True),fill=NAVY)
    for i in range(5):
        y=86+i*71
        d.text((22,y+12),f'Fold {i}',font=font(25,True),fill=NAVY)
        for j in range(5):
            x=149+j*133
            d.rectangle((x,y,x+126,y+56),fill=SEA if i==j else PALE)
            d.text((x+63,y+28),'Validate' if i==j else 'Train',font=font(22,True),
                   anchor='mm',fill='white' if i==j else NAVY)
    d.rectangle((847,86,1055,426),fill=NAVY)
    d.text((951,256),'Test once',font=font(26,True),fill="white",anchor="mm")
    d.text((24,454),'Each column represents ten distinct subjects. No test cases enter the five fits.',font=font(24),fill=NAVY)
    im.save(out/'a-split.png')



def review_examples(out):
    # File-coordinate schematic based on the Case_001 example in Chapter 91.
    im = Image.new("RGB", (1100, 426), "white")
    d = ImageDraw.Draw(im)
    for i, (start, end, title) in enumerate(((5,14,"Reference"),(7,15,"Prediction"),(5,15,"Compare"))):
        off = 34+370*i
        d.text((off+145,20), title, font=font(29,True), fill=NAVY,anchor="mm")
        for col in range(5,16):
            x = off+26*(col-5)
            d.text((x+12,63), str(col), font=font(18),fill=NAVY,anchor='mm')
            for row in range(10):
                y = 84+26*row
                color = SEA if start <= col <= end else PALE
                if i == 2:
                    color = '#D08226' if col < 7 else '#8362B1' if col > 14 else SEA
                d.rectangle((x,y,x+24,y+24),fill=color)
    for i,(name, color) in enumerate((("Missed (FN)",'#D08226'), ("Shared (TP)",SEA), ("Extra (FP)",'#8362B1'))):
        x=68+370*i
        d.rectangle((x,375,x+30,405),fill=color)
        d.text((x+45,390),name,font=font(24,True),fill=NAVY,anchor="lm")
    im.save(out/'a-agreement.png')
    prior = Path(__file__).resolve().parents[2] / "docs/assets/manual"
    for src, dest, box in (("c-338","rowdetail",(0,0,458,161)),
                           ("c-309","counts",(286,0,655,67)),
                           ("stroke","erase",(271,0,534,185)),
                           ("c-304","pairinput",(0,0,477,161))):
        with Image.open(prior/(src+".png")) as photo:
            detail = photo.crop(box)
            detail.resize((detail.width*2,detail.height*2), Image.Resampling.LANCZOS).save(out/("a-"+dest+".png"))


def render(raw, out):
    out.mkdir(exist_ok=True, parents=True)
    review_examples(out)
    for mode in ('edges', 'parallel'):
        im = Image.new("RGB",(1100,510),"white")
        d = ImageDraw.Draw(im)
        def block(x,y,one,two,shade=NAVY):
            d.rounded_rectangle((x,y,x+305,y+108),10,fill=shade)
            d.text((x+152,y+32),one,fill="white",font=font(25,True),anchor='mm')
            d.text((x+152,y+76),two,fill="white",font=font(22),anchor='mm')
        def arrow(points):
            d.line(points,fill=SEA,width=6)
            x,y=points[-1]
            d.polygon([(x-12,y-17),(x+12,y-17),(x,y+2)],fill=SEA)
        block(396,5,'input.image','3D CT • HU')
        arrow([(549,113),(549,154),(170,154),(170,196)])
        block(18,199,'localize.image','3D locator',SEA)
        if mode=='parallel':
            arrow([(549,154),(922,154),(922,196)])
            block(770,199,'airway.image','3D airway model',SEA)
            for x, name, key in [(18,'vertebrae','localize.labels'), (770,'trachea','airway.labels')]:
                arrow([(x+152,307),(x+152,394)])
                block(x,396,name,key)
            d.text((547,244),'Independent inputs',fill=NAVY,font=font(26,True),anchor='mm')
            d.text((547,280),'Sequential execution',fill=SEA,font=font(24),anchor='mm')
        else:
            arrow([(549,154),(549,196)])
            block(396,199,'select.image','3D source for rule')
            arrow([(170,307),(170,350),(464,350),(464,393)])
            d.text((195,313),'localize.labels',fill=SEA,font=font(24))
            arrow([(549,307),(549,393)])
            block(396,396,'select','index + CT plane',SEA)
            arrow([(701,451),(737,451),(737,349),(922,349),(922,393)])
            d.text((744,313),'select.image',fill=SEA,font=font(24))
            block(770,396,'segment.image','2D tissue model')
        im.save(out/('a-'+mode+'.png'))
    lessons(out)
    for k, rows in FLOWS.items():
        flow(rows).save(out / ('a-' + k + '.png'))
    for src in raw.glob('*.png'):
        name = src.stem
        im = Image.open(src).convert("RGB")
        if name in MARKS:
            d = ImageDraw.Draw(im)
            for i, (x, y) in enumerate(MARKS[name], 1):
                d.ellipse((x-15, y-15, x+15, y+15), fill="#78E4D9", outline=NAVY)
                d.text((x, y), str(i), font=font(19, True), anchor="mm", fill=NAVY)
        im.save(out / ('a-' + name + '.png'), optimize=True)
    for name, (source, box) in DETAILS.items():
        path = raw / (source + '.png')
        if path.is_file():
            Image.open(path).convert('RGB').crop(box).save(out / ('a-'+name+'.png'))


if __name__ == '__main__':
    render(Path(sys.argv[1]), Path(sys.argv[2]))
