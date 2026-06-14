
import re

path = r'D:\code\jushuitan_-ai\jst_rag_bot	ext_to_sql_service.py'
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

# Find the broken _fallback_fuzzy and delete it
start = content.find('def _fallback_fuzzy')
end = content.find('def _fast_lookup_query', start)
if end < 0:
    end = content.find('def _build_trend_analysis', start)

content = content[:start] + content[end:]

with open(path, 'w', encoding='utf-8') as f:
    f.write(content)
print('Deleted broken fallback functions')
