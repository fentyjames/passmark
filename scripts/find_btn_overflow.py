import glob
import re

matches = []
for f in glob.glob('templates/**/*.html', recursive=True):
    content = open(f, encoding='utf-8').read()
    for m in re.finditer(r'class="[^"]*al-btn[^"]*"', content):
        cls = m.group(0)
        if 'al-btn-secondary' in cls and 'al-btn-sm' in cls:
            # Get surrounding context
            start = max(0, m.start() - 100)
            end = min(len(content), m.end() + 100)
            matches.append((f, cls, content[start:end]))

print(f"Total matching elements: {len(matches)}")
for f, cls, ctx in matches:
    print(f"\n--- {f} ---")
    print(cls)
    print("Context:", re.sub(r'\s+', ' ', ctx).strip())
