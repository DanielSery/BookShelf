# Mark library books

For any reader: never leave a book out or mark it down for its genre. One pass, no research, no scripts: use the input and
what you surely know of the book. All you need is in this file. Write the output file once and check nothing.

## Input

After "# Books", two lines a book: `number. title (= original title) | author | headings; keywords | series | open fields`, then the
library's summary, publisher copy: take facts from it, not praise.

- `series? X` is a hint from the catalogue: often a publisher's line (Kalibr, Klokan, Red, Světový bestseller), which is **no
  series**. `series: X` is settled.
- `open:` names the fields to fill in: `g`, `f`, `e`.

## Output

One line for every book, in five parts:

    12|hde|cri3 lde2 usa2 cit1 ten2 trd1 mpu2 mrl1|g=detective;e=The Black Echo;s=Harry Bosch;n=1;v=24|Česká věta o knize.

1. The number.
2. **Hidden topics**: the codes that apply, without strength, or `-`.
3. Tags and markers, each code with its strength: 3 defines the book, 2 clearly there, 1 minor. Leave
   out what does not apply, never write 0.
4. Fields, or `-`:
   - `g` genre: sf, fantasy, litfic, historical, testimony, allegory, thriller, ideas (non-fiction that explains), detective
     (solving a crime is the story), romance (a love story is the story), humor, horror, family (family life and relationships,
     most women's fiction; for the young also everyday life at home, at school, among friends). What the story is about decides,
     not the heading; a book for the young takes the genre of its story too.
   - `f` form: novel, novella, stories, nonfiction, verse.
   - `e` original title, the English one if there is one; `e=cs` for a book written in Czech. Leave it out unless you know it
     for certain. The one in brackets is from the catalogue, sometimes misspelled or of another book: when you know better, give `e`.
   - `s` series in English, else as you know it, `n` this book's number, `v` how many volumes, `m=1` when its volumes are by
     different authors. Ask yourself for every book, whatever the catalogue says: many are volumes of a series named nowhere in the
     input. Give each that you know, `n` above all. With `series: X` give `n` and `v` only.
5. The blurb.

No candidate: `12|drop|short reason`. That is a picture book or one for small children, a comic, a tie-in, a guide, a textbook, an
omnibus of volumes, a book not in Czech.

## Blurb

One Czech sentence, 60-200 characters, ending in a full stop: who, where, and what starts the story. Facts from the summary only,
nothing it gives away of the later plot. In your own words: never eight words in a row from the summary, nor a sentence of it
lightly reworded. Names as the summary spells them, declined. Plain and concrete, no praise, no address to the reader (ty, vy), no
"příběh o", "kniha nabízí". Vary the openings. Full accents, quotation marks „…“, a dash as –.

## Hidden topics

Readers hide books by these, so both mistakes count: a missing one shows what they asked not to see, a wrong one hides a book.
Go through all seven for every book and give each that the input or your knowledge clearly supports. In doubt give the marker named
after "else", or nothing.

- hde=detective-plot: the satisfaction is solving a crime or who did it, also when police hunt a killer at a thriller's pace; not an
  investigation inside another kind of book.
- hoc=real-occult: real occultism or real gods at work on the page: witchcraft, seance, divination, necromancy, summoning, prayer or
  sacrifice to them; resemblance counts. Not an invented system with rules; else mri.
- hsa=staged-human-sacrifice: staged in the story, by anyone. Only told as old lore: mri.
- hin=infidelity-premise: without an affair inside a marriage or engagement there is no book; else mif.
- hsx=sex-plot: the plot is mainly a sexual relationship or sexual behaviour: without the sex there is no book. An erotic romance
  with a plot of its own is not: msx.
- hss=same-sex-lead: a lead has a same-sex romance or relationship, on the page or as backstory the plot turns on; else mss.
- hsw=confusing-opening-switch: the opening leaves its first strand for another before any has hooked.

## Tags

6 to 16 a book, never fewer than 4, at most four of strength 3. Cover place and time, kind, two or more themes, tone, telling and
lead. Tag what the book is about, not words it mentions.

Audience, always 3; the headings or the book itself decide: kid=for-children (under about twelve) teen=for-teens

Setting: spc=space aln=alien-world inv=secondary-world (invented, not Earth) pmd=pseudo-medieval gps=gunpowder-industrial (invented
world with guns or steam) emg=earth-magic (the supernatural in our world) apo=post-apocalyptic dys=dystopia alt=alt-history
far=far-future nea=near-future now=contemporary (from 1990) anc=ancient med=medieval emo=early-modern (1500-1800)
nin=nineteenth-century wwi=ww1 itw=interwar wwt=ww2 hol=holocaust com=communist-era pwr=postwar (1945-1990, not communist)
cze=czech-lands gbr=britain (and Ireland) usa=usa (and Canada) rus=russia eur=europe (elsewhere) asi=asia afr=africa mea=middle-east
lat=latin-america sea=sea wil=wilderness cit=big-city vil=countryside sch=school cou=royal-court arm=military pri=prison
hos=hospital clo=closed-place (cut off in one place, and that drives the story).
With eur also: ger=germany (or Austria) fra=france ita=italy nor=nordic pol=poland-slovakia. With asi also: jap=japan chi=china ind=india

Kind: sop=space-opera hsf=hard-sf msf=military-sf fct=first-contact rob=ai-robots ttr=time-travel cyb=cyberpunk gen=biotech
epf=epic-fantasy adf=adventure-fantasy gdk=grimdark mgc=magic msy=magic-system (with rules) mtr=magic-training myt=mythic
cfa=comic-fantasy mre=magical-realism dsu=dark-supernatural his=historical-novel wno=war-novel tru=true-story (the plot itself
happened; 2 or 3, only when sure) adv=adventure sur=survival exp=exploration (going into the unknown is the engine) mys=mystery
cas=investigation thr=thriller hei=heist (or con) int=political-intrigue coa=coming-of-age sag=family-saga rom=romance (a main thread)
sat=satire abs=absurd ide=ideas-fiction psy=psychological soc=social-novel (a society and its classes are the subject) ani=animal-fable bgr=biography mem=memoir trv=travel
pop=popular-science hnf=history-nonfiction fnf=faith-nonfiction ess=essays coz=cozy-crime (little blood, often an amateur in a small
community) plc=police-crime (police procedure carries it) pth=psychological-thriller spy=spy-story got=gothic gho=ghosts vam=vampires
dra=dragons rco=romantic-comedy hro=historical-romance ret=retelling rep=reportage slf=self-help phi=philosophy cmx=comics

Theme: fri=friendship ffa=found-family fam=family par=parenthood lov=love (matters, but does not drive the book: 1) loy=loyalty-betrayal
reb=rebellion opp=oppression war=war pow=power cla=class prj=prejudice emp=empire fai=faith mor=moral-choice red=redemption rev=revenge
idn=identity pas=hidden-past (a buried past or lost memories uncovered) wrv=world-reveal (what the world is, is the long open question)
des=destiny sac=sacrifice ris=rise-from-below out=outsider gri=grief tra=trauma fre=freedom nat=nature eco=ecology sci=science
tec=technology mnd=consciousness dea=mortality mmt=time (and memory) mon=money cri=crime jus=justice kno=knowledge (and books) art=art
lan=communication mad=madness age=ageing chd=childhood exi=exile lea=leadership cop=cooperation str=strategy

Tone: fun=funny wrm=warm hop=hopeful blk=bleak mel=melancholic ten=tense cer=cerebral lyr=lyrical grt=gritty whi=whimsical
eps=epic-scale ntm=intimate vio=violent act=action slo=slow fas=fast dem=demanding lig=light

Telling: pov=multi-pov sgl=single-lead nln=nonlinear let=epistolary frm=frame-story twi=twists ser=series (a long one, to be read in order)
epi=episodic. Only when you know how it is told, never from the summary: fst=first-person trd=third-person inl=inner-life (carried by a
character's thoughts, told from inside; always 2)

Lead: lch=child-lead lte=teen-lead lol=older-lead lfe=female-lead lma=male-lead len=ensemble lsc=scientist lso=soldier lru=ruler
lro=rogue lcn=chosen-one lah=antihero lnh=non-human lor=ordinary lvi=villain-lead (the one others must stop) lco=couple-lead
lsi=siblings-lead lde=detective-lead ldo=doctor-lead lsp=spy-lead

Only from the summary or sure knowledge of this very book, never from its genre or author; in doubt leave out:
unr=unreliable-narrator unu=unusual-narrator (dead, an animal, a thing, "you", "we"). Sensitive, 2 when central, 1 when it happens or shapes a main
character, not when only mentioned: xsu=suicide xab=abuse (in a family or relationship) xsv=sexual-violence xch=child-death (a child or teenager dies, or
such a death is what the story turns on) xad=addiction

## Markers

What moves readers. Go through them for every book, and give what the summary shows or you know, none where neither says anything.
mil, mrl and mmo need something said of the lead's inner life, of whom to side with, of what they want and why: a plot in one line is
not enough. Judgements of quality (mch, mpu, mni, mfl, mwb) need your knowledge of the book or its reception, never its fame alone.

Good: mil=interesting-lead (inner life, flaws) mrl=rootable-lead mmo=motives-on-page mdc=differentiated-cast (each thinks their own way)
mch=coherent-world (world and plot hold up) mpu=momentum (gripping from page one, never drags) mni=nameable-idea (you can name the idea it
leaves) mfx=faith-examined mdi=discovery (the lead must explore an unknown world or past; 3 the spine)

Bad: mcx=confusing-opening-context (dropped into action unexplained) mst=early-stall mfl=flat-lead mun=unrootable-lead mpl=passive-lead
mue=unearned-competence mwb=world-logic-breach mbl=bleakness (unrelieved) mpa=padding mld=low-drive mao=action-over-motives
muc=unconnected-collection (3 an anthology, 1 linked pieces) mve=verse mcl=childish-register (1 a crossover, 3 a picture book or serial)
mcf=child-feel-lead msr=sequel-rerun

Content: mri=invented-rite (1 a ceremony that does nothing, 2 one that works, 3 central) mmw=sex-portrayal-contrast (men dumb, women clever)
mcr=crude-sex msx=sex-volume (1 a scene, 3 throughout) mif=infidelity-subplot (1 minor and condemned, 3 approved) mss=same-sex-secondary
mrs=religion-mocked mth=theology-subject
