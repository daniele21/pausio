import unittest
from pausio.motion_ac import plan
from pausio.scene_templates import compose_scene_events, validate_scene


def proposal(direction="AI locale sul telefono", beats=None):
    return dict(alternative_id="one", commands=[], direction_label=direction, visual_beats=beats or [])


class MotionTests(unittest.TestCase):
    def test_speech_mapping_and_replay(self):
        clips = [dict(start_ms=500,end_ms=8500,speed_pct=200),dict(start_ms=0,end_ms=6000)]
        groups = [[dict(start_ms=700+i*200,text=t) for i,t in enumerate("Funziona senza internet?".split())],
                  [dict(start_ms=i*240,text=t) for i,t in enumerate("Il modello gira sul telefono.".split())]]
        alt = proposal()
        for _ in range(2):
            plan(alt,dict(thesis="Senza internet"),clips,groups)
        scenes = [c["payload"]["scene"] for c in alt["commands"]]
        self.assertEqual([(s["template"],s["start_ms"]) for s in scenes],[("motion_a",100),("motion_c",4000)])
        ass = compose_scene_events(scenes,10000)
        self.assertIn("Plus Jakarta Sans",ass)
        self.assertIn("Sul dispositivo",ass)
        self.assertIn("internet?",ass)
        with self.assertRaises(ValueError):
            validate_scene(dict(scenes[0],content={"html":"bad"}),10000)

    def test_no_speech_no_graphic(self):
        for direction, muted, text in [("Solo volto",False,"Telefono offline?"),
                                       ("Telefono",True,"Telefono offline?"),
                                       ("Telefono",False,""),("Mercato",False,"Telefono offline?")]:
            alt = proposal(direction)
            plan(alt,{},[dict(start_ms=0,end_ms=4000,muted=muted)],
                 [[dict(start_ms=0,text=w) for w in text.split()]])
            self.assertFalse(alt["commands"])

    def test_directed_c(self):
        beat = dict(kind="motion_c",label="Flusso|Testo|AI|Risposta",duration_ms=3800,output_start_ms=100)
        alt = proposal(beats=[beat])
        clips = [dict(start_ms=0,end_ms=4000)]
        with self.assertRaises(ValueError):
            plan(alt,{},clips,[[]])
        plan(alt,{},clips,[[dict(start_ms=200,text="Testo")]])
        self.assertEqual(alt["commands"][0]["payload"]["scene"]["content"]["input"],"Testo")

    def test_explicit_bounds_and_escaping(self):
        beat = dict(kind="motion_a",label=r"AI|{\pos(2,3)}|Risposta",duration_ms=3000,output_start_ms=0)
        clips = [dict(start_ms=0,end_ms=6500)]
        groups = [[dict(start_ms=10,text="Testo"),dict(start_ms=2700,text="Testo")]]
        alt = proposal(beats=[beat])
        plan(alt,{},clips,groups)
        scene = alt["commands"][0]["payload"]["scene"]
        self.assertNotIn(r"\pos(2,3)",compose_scene_events([scene],6500))
        for bad in [dict(beat,duration_ms=200),dict(beat,label="Too|few"),
                    dict(beat,output_start_ms=4000)]:
            with self.assertRaises(ValueError):
                plan(proposal(beats=[bad]),{},clips,groups)
        with self.assertRaises(ValueError):
            plan(proposal(beats=[beat,dict(beat,output_start_ms=2600)]),{},clips,groups)

    def test_three_steps_and_manual_graphic(self):
        clips = [dict(start_ms=0,end_ms=6000)]
        groups = [[dict(start_ms=i*300,text=w) for i,w in enumerate(
            "Prima leggi, poi scrivi, infine verifica.".split())]]
        alt = proposal("Come fare la verifica")
        plan(alt,{},clips,groups)
        self.assertEqual(alt["commands"][0]["payload"]["scene"]["content"]["node"],"scrivi")
        alt["commands"] = [dict(type="image.overlay.add",payload={})]
        plan(alt,{},clips,groups)
        self.assertEqual(len(alt["commands"]),1)
