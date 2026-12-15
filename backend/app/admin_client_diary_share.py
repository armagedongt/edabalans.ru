"""Whitelisted client snapshot, rendered with the same presentation source."""
import base64
import json
from datetime import date
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

class ShareCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=60)
    icon: str = Field(default="", max_length=12)
    label: str = Field(max_length=100)
    grams: FiniteFloat | None = None
    scores: list[FiniteFloat] = Field(default_factory=list, max_length=100)

class ShareEnergy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base: FiniteFloat | None = None
    tef: FiniteFloat | None = None
    stepKcal: FiniteFloat | None = None
    expense: FiniteFloat | None = None

class ShareWorkout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=4000)
    label: str = Field(max_length=4000)
    details: str = Field(default="", max_length=4000)
    kcal: FiniteFloat | None = None
    source: Literal["strength", "diary"] = "diary"

class ShareMeals(BaseModel):
    model_config = ConfigDict(extra="forbid")
    breakfast: FiniteFloat | None = None
    lunch: FiniteFloat | None = None
    dinner: FiniteFloat | None = None
    snacks: FiniteFloat | None = None
    reported_total: FiniteFloat | None = None
    count: int | None = Field(default=None,ge=0,le=100)

class ShareDisplay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bju: bool = False
    meals: bool = False
    energy: bool = False

class ShareDay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: date
    p: list[FiniteFloat | None] | None = Field(default=None, max_length=17)
    scores: list[FiniteFloat | None] | None = Field(default=None, max_length=17)
    total: FiniteFloat | None = None
    div: int | None = Field(default=None, ge=0, le=17)
    weight: FiniteFloat | None = None
    weightSma: FiniteFloat | None = None
    weightDelta: FiniteFloat | None = None
    weeklySteps: FiniteFloat | None = None
    weeklyCount: int | None = Field(default=None,ge=0,le=7)
    steps: FiniteFloat | None = None
    kcal: FiniteFloat | None = None
    protein: FiniteFloat | None = None
    fat: FiniteFloat | None = None
    carbs: FiniteFloat | None = None
    training: FiniteFloat | None = None
    trainingName: str = Field(default="", max_length=4000)
    trainingEstimated: bool = False
    stepsQualifier: Literal["", ">", "≥"] = ""
    stepsLowerBound: FiniteFloat | None = None
    meals: ShareMeals | None = None
    trainingFact: int | None = Field(default=None, ge=0, le=1)
    computedEnergy: ShareEnergy | None = None
    workouts: list[ShareWorkout] = Field(default_factory=list, max_length=50)

class ClientShareData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    startDate: date
    fromDate: date
    toDate: date
    display: ShareDisplay = Field(default_factory=ShareDisplay)
    categories: list[ShareCategory] = Field(max_length=17)
    days: list[ShareDay] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def valid_range(self):
        if not self.startDate <= self.fromDate <= self.toDate:
            raise ValueError("Invalid range")
        dates=[d.date for d in self.days]
        if len(set(dates)) != len(dates) or min(dates)<self.startDate or (max(dates)-self.startDate).days>=2000 or (self.toDate-self.startDate).days>=2000:
            raise ValueError("Invalid days")
        if any(d.p is not None and (len(d.p)!=len(self.categories) or d.scores is None or len(d.scores)!=len(self.categories)) for d in self.days):
            raise ValueError("Category scores required")
        return self

def client_snapshot(data: ClientShareData, static: Path) -> str:
    # Only whitelisted values enter the document: no executable markup, CRM identity/notes or edit history.
    payload=json.dumps(data.model_dump(mode="json"),ensure_ascii=True).replace("<", "\\u003c")
    tags=(static/"client-dashboard-workout-tags.mjs").read_text(encoding="utf-8").replace("export function ","function ")
    view=(static/"client-dashboard-view.mjs").read_text(encoding="utf-8").replace("import {workoutItems,workoutTags} from './client-dashboard-workout-tags.mjs';","").replace("export function ","function ")
    css=(static/"client-dashboard-view.css").read_text(encoding="utf-8")
    fonts=""
    for subset in ["latin","cyrillic"]:
        raw=base64.b64encode((static/"fonts"/f"manrope-{subset}-v1.woff2").read_bytes()).decode("ascii")
        fonts+=f"@font-face{{font-family:Manrope;font-style:normal;font-weight:200 800;src:url(data:font/woff2;base64,{raw})}}"
    logo=base64.b64encode((static/"homepage-preview"/"favicon-no-outline.png").read_bytes()).decode("ascii")
    sprite=(static/"ui-icons/lucide.svg").read_text(encoding="utf-8")
    # All code/styles/assets are canonical local build inputs. Opaque-origin iframe cannot use storage/network.
    script=tags+"\n"+view+"\nconst data="+payload+";const root=document.querySelector('#client-view');const view=mountClientDiaryView(root,{storageKey:'client-readonly',clientView:true,initialToggles:data.display,initialDays:Math.min(100,data.days.length),features:['quality','heat','daily','chart'],iconHref:name=>'#'+name,data,calculateDayEnergy:r=>r.computedEnergy});view.setRange(data.fromDate,data.toDate);"
    return '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Дневник</title><style>'+fonts+css+'body{margin:0;background:#f4f5f8}.client-heading{display:flex;align-items:center;gap:10px;padding:12px;font:14px Manrope,sans-serif}.client-heading img{width:28px;height:28px}.client-readonly .chart-toolbar,.client-readonly .chart-config,.client-readonly [data-diary-section=chart]>.heading,.client-readonly .diary-period,.client-readonly [data-toggle],.client-readonly [data-add-days],.client-readonly [data-more-heat]{display:none!important}.client-readonly .data-table{width:auto}.sprite{display:none}</style><header class="client-heading"><img alt="" src="data:image/png;base64,'+logo+'"><span>Дневник питания и активности · просмотр</span></header><div class="sprite">'+sprite+'</div><main id="client-view" class="client-readonly"></main><script type="module">'+script+'</script></html>'
