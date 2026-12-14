import urllib.request
import urllib.parse
import ssl
import json
import re

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

tiers = {
    'WASSCE': ['Mathematics', 'English Language', 'Biology', 'Chemistry', 'Physics', 'Economics', 'Government'],
    'BECE': ['Mathematics', 'English Language', 'Integrated Science', 'Social Studies'],
    'NPSE': ['Mathematics', 'English Language', 'General Paper']
}

for tier, subjs in tiers.items():
    print(f"=== {tier} ===")
    for subj in subjs:
        url = f"https://127.0.0.1:8001/exams/practice/?tier={tier}&subject={urllib.parse.quote(subj)}&count=60"
        try:
            req = urllib.request.Request(url)
            html = urllib.request.urlopen(req, context=ctx).read().decode('utf-8')
            m = re.search(r'<script id="cbt-questions" type="application/json">(.*?)</script>', html, re.DOTALL)
            pool_m = re.search(r'(\d+)\s+national bank question', html)
            badge_m = re.search(r'<p class="text-on-grad-muted text-xs mt-2">(.*?)</p>', html, re.DOTALL)
            clean_badge = re.sub(r'\s+', ' ', badge_m.group(1)).strip() if badge_m else ''
            if m:
                data = json.loads(m.group(1))
                print(f"  {subj}: {len(data)} questions | Badge: {clean_badge[:60]}...")
            else:
                print(f"  {subj}: script not found")
        except Exception as e:
            print(f"  {subj}: ERROR {e}")
