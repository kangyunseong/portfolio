"""Execute the published storage function with synthetic browser elements and SQLite."""
from pathlib import Path
import contextlib
import importlib.util
import io
import json
import sys
import types
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

HERE=Path(__file__).resolve().parent
engine=create_engine('sqlite:///:memory:')
Session=sessionmaker(bind=engine)
database=types.ModuleType('database');database.Base=declarative_base()
sys.modules['database']=database
spec=importlib.util.spec_from_file_location('public_models',HERE/'src/models.py')
models=importlib.util.module_from_spec(spec);spec.loader.exec_module(models)
models.Base.metadata.create_all(engine)

class Element:
    def __init__(self,name): self.name=name
    def find_element(self,by,selector):
        values={'.txt_box .tit span':self.name,'.txt_box p':'Synthetic course text','.f_wrap p':'주소 Synthetic address'}
        return types.SimpleNamespace(text=values[selector])
class Browser:
    def get(self,url): assert url=='https://example.invalid/course'
    def find_elements(self,by,selector): return [Element('Park'),Element('Park'),Element('Museum')]

scope={'SessionLocal':Session,'Course':models.Course,'CoursePlace':models.CoursePlace,
       'By':types.SimpleNamespace(CSS_SELECTOR='css'), 'time':types.SimpleNamespace(sleep=lambda _:None),
       'get_coordinates_from_address':lambda _:(127.0,36.5)}
exec(compile((HERE/'src/course_storage_excerpt.py').read_text(encoding='utf-8'),'course_storage_excerpt.py','exec'),scope)
with Session() as db:
    db.add(models.Place(name='Park',category='synthetic',description='Original place description'))
    db.commit()
info={'name':'Synthetic course','url':'https://example.invalid/course'}
observed=[]
for run in [1,2]:
    with contextlib.redirect_stdout(io.StringIO()): scope['crawl_travel_course'](Browser(),info)
    with Session() as db:
        row={'run':run,'courses':db.query(models.Course).count(),'course_places':db.query(models.CoursePlace).count(),'places':db.query(models.Place).count(),'original_description':db.query(models.Place).one().description}
        assert row=={'run':run,'courses':1,'course_places':2,'places':1,'original_description':'Original place description'}
        observed.append(row)
assert 'description' in models.Festival.__table__.columns
result={'kind':'synthetic public-code reproduction','scope':'real SQLAlchemy models and verbatim course storage function; fake browser, fake geocoding, in-memory SQLite; not a live crawl or concurrency test','input_places':['Park','Park','Museum'],'runs':observed,'festival_description_column':True}
(HERE/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('semo: duplicate relations, original place preservation, rerun and description field passed')
