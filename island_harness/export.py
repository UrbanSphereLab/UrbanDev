"""Assemble the data directory consumed by the 812 planning page."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .evaluate import digest, save
from .review import publish


LABELS = dict(street='入口正面',oblique='侧面',detail='门板细节',relit='换光',bench='木凳')


BLOCK_LABELS = dict(street='工场街景',shutter='装卸月台',stoop='工场门前',cafe='街角咖啡馆',
                    facade='工场立面',crossing='街口',approach='主街',reverse='沿街住宅',
                    terrace='露台',apartments='公寓',corner='转角',context='街区俯瞰',
                    neighbour='邻街住宅',delivery='货运入口',coffee='咖啡馆门前',roots='路肩树根',
                    timber='木廊咖啡馆',ramp='坡道入口',home='木屋临街面',entrywalk='入户步道')


def block_views(batch,approval,output,city_hash):
    """Export independently reviewed cuts without reusing any entrance filenames."""
    info = publish(batch,output,approval)
    if info['cityHash'] != city_hash or info['scope'] != 'block_views' or info['lot'] != 'L0043':
        raise ValueError('Different block review')
    views = []
    for row in info['frames']:
        key = row['name']
        name = 'block-'+key+'-'+row['sha256'][:16]+'.png'
        source = output/row['file']
        views.append(dict(file=name,sha256=row['sha256'],bytes=source.stat().st_size,
                          label=BLOCK_LABELS[key],width=3840,height=2160,scope='block_views',
                          receiptHash=info['receipt_sha256'],reviewHash=info['review_sha256']))
        source.rename(output/name)
        row['file'] = name
    save(output/'review.json',info)
    return views


def export(run, dest, batch=None, planning=None, block=None, approval=None):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    city = (run/'city.json').read_bytes()
    plan = json.loads(city)
    if plan['seed'] != 812 or plan['months'] != 184:
        raise ValueError('This Studio adapter expects the Tide 812 scenario')
    key = digest(city)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as temp:
        public = Path(temp)/'town'
        views = []
        if batch:
            info = publish(batch, public)
            if info['cityHash'] != key or info['lot'] != 'L0043':
                raise ValueError('Entrance from a different city or lot')
            for row in info['frames']:
                views.append(dict(file=row['file'], sha256=row['sha256'],
                                  bytes=(public/row["file"]).stat().st_size,
                                  label=LABELS[row['name']],width=3840,height=2160))
        else:
            public.mkdir()
        if block is not None:
            reviewed = Path(temp)/'reviewed'
            cuts = block_views(block,approval,reviewed,key)
            for cut in cuts:
                (reviewed/cut['file']).rename(public/cut['file'])
            (reviewed/'review.json').rename(public/'block-review.json')
            views = cuts+views
        (public/'city.json').write_bytes(city)
        if planning is not None:
            details = json.loads(planning.read_bytes())
            flow = details['drainage']
            if (details['cityHash']!=key or flow['cityHash']!=key
                    or details['summary']['cityHash']!=key or flow['schema']!='island-drainage/1'):
                raise ValueError('Wrong site or drainage plan')
            save(public/'planning.json',{k:details[k] for k in
                ('cityHash','drainage','summary','paths','lifts','approaches') if k in details})
        media = dict(cityHash=key,views=views,match=False,blocked=False)
        if planning is not None:
            media["planning"] = True
        for live,name in ((False,'offline'),(True,'match')):
            path = run/name/'report.json'
            if live and not path.exists():
                continue
            report = json.loads(path.read_bytes())
            if report['cityHash'] != key or report['modelEvidence'] is not live:
                raise ValueError('Wrong game report')
            if live:
                media.update(match=True,blocked=report['responses']==0)
            save(public/(name+'.json'),report)
        save(public/'media.json',media)
        public.rename(dest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--batch', type=Path)
    parser.add_argument('--planning', type=Path, help="Optional planning.json from island_harness.site")
    parser.add_argument('--block', type=Path, help='Optional independently reviewed street-view batch')
    parser.add_argument('--approval', type=Path, help='Independent decision for --block')
    args = parser.parse_args()
    export(args.run,args.destination,args.batch,args.planning,args.block,args.approval)
