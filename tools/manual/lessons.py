"""Build the exercise directory from numbered lesson starts, preserving local IDs."""
from collections import defaultdict
import re

COURSES = {
    "Start": ("First session", "case", "Extract all files. Work locally on a fresh case."),
    "Viewer": ("Images and regions", "inputs", "Use Standard Viewer. Keep the DICOM and NIfTI exercises in separate projects."),
    "Masks": ("Segmentation and Statistics", "practice", "Start each trial on a clean copy. Lab uses Field with Truth. Keep Shift for comparison."),
    "Scene": ("3D rendering", "terms3d", "Use an available 3D window. Gradient goes with Shells. Chest goes with Flow and Pair."),
    "Film": ("Rotation films", "previewspin", "Prepare the specified scene, camera and layer visibility. Choose a new MP4 destination."),
    "Vessel": ("Vascular paths and CPR", "arteries", "Use the named Vascular folder. Select its matching mask when required. Save each path before changing cases."),
    "Lung": ("Lung perfusion", "lungfiles", "Use Pulmonary/Thoracic, Signal and Sides. Keep a clean copy before applying a package."),
    "Batch": ("Twelve-case study", "study7503", "Use Batch/Cases in a fresh project. Signal study means the saved collection from exercise 5."),
    "Blocks": ("Three-case study", "blockfiles", "Use Blocks/A, B and C in a separate project. Follow the worked case from import to export."),
    "AI": ("Local AI", "kitmore", "The files support design and simulation. Actual execution requires a compatible runtime and, for prediction, trusted weights."),
}


def starting_point(course, n):
    if course == 'Viewer':
        return 'Study' if n <= 4 else {7:'Thorax + Signal',9:'Signal',11:'Saved fusion and rulers'}.get(n, 'Thorax')
    if course == 'Masks':
        return 'Thorax' if n <= 3 else 'Field + Isolate' if n <= 8 else 'Field + Truth' if n != 17 else 'Saved trial 15'
    if course == 'Scene':
        return 'Lab/Field + Truth' if n in (23,24) else 'Stage/Chest' if n in (7,8,9,10,12,14,20,21,22) else 'Stage/Gradient'
    if course == 'Film':
        return 'Stage/Chest' if n == 5 else 'Stage/Gradient'
    if course == 'Vessel':
        return ('Straight Straight Curve Straight Focal Focal Aorta Tortuous Focal Tortuous Tortuous Tortuous Tortuous Tortuous Tortuous Focal Aorta Oblique Focal Tortuous Aorta Focal Aorta Aorta').split()[n-1]
    if course == 'Lung':
        return {20:'Sides',21:'Tenfold',25:'Signal and Later'}.get(n, 'Original inputs' if n <= 8 else 'Masked Study Signal')
    if course == 'Batch':
        return {1:'Viewer',2:'Empty manager',3:'Cases',4:'Intake project',5:'Signal study',6:'Case_001 CT + Signal',
                7:'Two sources',22:'Disposable copy',24:'Saved run',25:'Saved run',26:'Examples',27:'Development copy'}.get(n, 'Signal study')
    if course == 'AI':
        if n < 6:
            return 'AI Engines'
        if n < 17:
            return 'AI/Development' if n < 14 and n != 7 else 'Batch/Cases/Case_001' if n == 7 else 'Own training run'
        return {17:'Completed fit',18:'Authorised package',19:'Model and CT',20:'Batch/Cases',21:'Copy of trial 20',22:'Eligible CT cases',
                23:'Batch/Cases',24:'Batch/Examples',25:'Completed fit',26:'Portable model',27:'AI/Design',28:'AI/Design',
                29:'Saved workflow',30:'Stage report',31:'Saved experiment',32:'AI/subjects.csv'}[n]
    return 'Thorax + Regions' if course == 'Start' else 'Blocks/A–C'


def lessons(topics, bodies):
    courses = defaultdict(dict)
    courses['Start'][1] = ('start', 'Open, measure, segment and save')
    courses['Blocks'][1] = ('blockstudy', 'Compare two readers on three cases')
    pattern = r'^\*\*(Exercise|3D exercise|Film|Lung exercise|Batch exercise|Tutorial) (\d+)\b'
    for k, body in bodies.items():
        group = topics[k]['group'].split()[0]
        if not group.isdigit():
            continue
        ch = int(group)
        for match in re.finditer(pattern,body,re.M):
            prefix, n = match[1], int(match[2])
            if prefix == 'Exercise':
                if ch > 54:
                    continue
                course = 'Viewer' if ch <= 14 else 'Masks' if ch <= 25 else 'Vessel'
            else:
                course = {'3D exercise':'Scene','Film':'Film','Lung exercise':'Lung','Batch exercise':'Batch','Tutorial':'AI'}[prefix]
            title = topics[k]['title'].split(None, 1)[1]
            title = {('Masks',1):'Paint a first label',('Masks',2):'Trim and undo a stroke',('Masks',11):'Remove noise and fill a cavity',
                     ('Masks',12):'Reverse the processing order',('Vessel',21):'Trace and measure the aorta'}.get((course,n),title)
            courses[course].setdefault(n,(k,title))
    return courses


def directory(topics, bodies, ref):
    courses = lessons(topics,bodies)
    listing = []
    intro = ["Begin with the first session. For an advanced study choose the relevant series directly. IDs combine a series with its original exercise number. A continuation or second screen belongs to its original exercise. The three-case Blocks walkthrough is one integrated study.",
             "| Series | Lessons and starting files |\n|---|---|"]
    for course,(title,setup,note) in COURSES.items():
        items = sorted(courses[course].items())
        tabs = []
        chunks = [items[i:i+10] for i in range(0,len(items),10)]
        if len(chunks)>1 and len(chunks[-1])<4:
            chunks[-1][:0]=chunks[-2][-3:]
            chunks[-2]=chunks[-2][:-3]
        for i,chunk in enumerate(chunks):
            key = 'course'+course.lower()+str(i+1)
            interval = str(chunk[0][0])+'–'+str(chunk[-1][0]) if len(chunk)>1 else '1'
            tabs.append('['+interval+']('+key+'.md)')
            text = note+' '+ref(setup,'Prepare the inputs')+'.\n\n| ID | Objective and section | Start with |\n|---|---|---|\n'
            for n,(target,task) in chunk:
                number = topics[target]['title'].split()[0]
                text += '| '+course+' '+str(n)+' | '+ref(target,(number+'  ' if number[0].isdigit() else '')+task)+' | '+starting_point(course,n)+' |\n'
            text+='\n[Tutorial catalogue](lessons.md) · [File guide](kit.md)'
            if course == 'Start':
                text += ' · '+ref('finish','Measure')+' · '+ref('firstmask','Save and reopen')
            elif course == 'Blocks':
                text += ' · '+ref('blocknew','Set up')+' · '+ref('blockpair','Compare')+' · '+ref('blockmatchout','Export')
            if i+1<len(chunks):
                text+=' · [Next lessons](course'+course.lower()+str(i+2)+'.md)'
            listing.append((key,title+'   /   '+interval,text))
        intro[1]+='\n| '+title+' | '+' · '.join(tabs)+'   ·   '+ref(setup,'Setup')+' |'
    intro.append('For a short route across subjects choose [learning pathways](paths.md). For individual commands use [What would you like to do?](tasks.md).')
    return [('lessons','Tutorial catalogue','\n\n'.join(intro))]+listing

