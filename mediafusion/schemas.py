from pydantic import BaseModel,ConfigDict,Field,HttpUrl
class SourceCreate(BaseModel):
    name: str = Field(min_length=1,max_length=120)
    base_url: HttpUrl
    enabled: bool = True
class SourceRead(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id:int
    name:str
    base_url:str
    enabled:bool
class MediaRead(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id:int
    title:str
    media_type:str
    year:int|None
    tmdb_id:int|None
    overview:str|None
    poster_path:str|None
