"""World-cursor sparring with two independent 946 sessions and a temporary save."""

import unittest
from unittest.mock import patch

from native946_give import SETTINGS_FIELDS
from native946_login import MessageReader
from native946_role_systems import save
import test_native946_wilderness_party as fixtures

mid = fixtures.mid


class SparringTests(unittest.TestCase):
    setUp = fixtures.WildernessPartyTests.setUp
    call = fixtures.WildernessPartyTests.call

    def set_pk(self, game, enabled=True):
        self.call(game,1490,*(int(enabled and field=='pk') for field in SETTINGS_FIELDS))

    def enter(self):
        for game in self.games:
            self.set_pk(game)
            self.svc.drain(game)
        return self.call(self.a,2176,self.b.character['id']),self.svc.drain(self.b)

    def finish_frame(self):
        for game in self.games:self.call(game,2184)

    def hero_camps(self, packets, message_id=2147):
        result={}
        for raw in packets:
            if mid(raw)!=message_id:continue
            reader=MessageReader(raw[3:])
            fighter=reader.integer()
            kind=reader.integer()
            reader.integer()
            reader.string()
            result[fighter]=reader.integer(),kind
        return result

    def skill_cooldowns(self, packets):
        result = {}
        for raw in packets:
            if mid(raw) != 2168:
                continue
            reader = MessageReader(raw[3:])
            actor = reader.integer()
            skills = [reader.integer() for _ in range(reader.take(1)[0])]
            remaining = [reader.integer() for _ in range(reader.take(1)[0])]
            self.assertEqual(len(skills), len(remaining))
            reader.finish()
            result[actor] = dict(zip(skills, remaining))
        return result

    def test_world_sparring_requires_two_opt_ins_and_visible_distinct_opponent(self):
        a,b=self.a.progression.cid,self.b.progression.cid
        self.set_pk(self.a)
        self.assertIn(98,map(mid,self.call(self.a,2176,b)))
        self.assertIn(98,map(mid,self.call(self.a,2176,a)))
        self.assertIsNone(self.a.battle)
        self.set_pk(self.b)
        prev=self.b.character['x']
        self.b.character['x']+=97
        self.assertIn(98,map(mid,self.call(self.a,2176,b)))
        self.b.character['x']=prev
        a_packets,b_packets=self.enter()
        self.assertTrue({2171,2147,2149,2151}<=set(map(mid,a_packets)))
        self.assertTrue({2171,2147,2149,2151}<=set(map(mid,b_packets)))
        self.assertEqual(self.hero_camps(a_packets),{a:(4,1),b:(3,1)})
        self.assertEqual(self.hero_camps(b_packets),{a:(3,1),b:(4,1)})
        blocked=next(p for p in self.call(self.a,2185,9,128,b) if mid(p)==98)
        self.assertIn('暂不支持消耗灵气',blocked.decode('gb18030','ignore'))
        self.assertEqual(self.svc.battles[a].state['orders'],{})

    def test_pvp_school_stunt_locks_previous_spell_without_writing_world_vitals(self):
        a,b=self.a.progression.cid,self.b.progression.cid
        for game,skill,school,speed in ((self.a,6139,16,24),(self.b,6107,17,10)):
            p=game.progression
            with p.transaction() as db:
                save(db,p.cid,'school',dict(school=school))
                db.execute('INSERT OR IGNORE INTO learned_skills VALUES (?,?,?)',(p.cid,skill,1))
                db.execute('UPDATE progression SET speed=?,mag=100,cor=100 WHERE character_id=?',(speed,p.cid))
            p.set_vitals(41,42)
        pet=self.b.summons.claim_starter()
        self.enter()
        battle=self.svc.battles[a]
        battle.state['fighters'][pet].update(mp=500,mpmax=500,learned_books=[dict(skill=337,level=20)])
        self.assertEqual(battle.state['fighters'][a]['hp'],battle.state['fighters'][a]['hpmax'])
        self.assertEqual(battle.state['fighters'][b]['mp'],battle.state['fighters'][b]['mpmax'])
        self.call(self.a,2178,1)
        self.call(self.b,2185,9,6107,b)
        self.call(self.b,2183,9,337,a)
        self.assertEqual(battle.state['fighters'][b]['role_last_spell'],6107)
        self.assertEqual(battle.state['fighters'][pet]['role_last_spell'],337)
        self.finish_frame()
        self.assertEqual(battle.state['round'],2)
        self.call(self.b,2178,1)
        self.call(self.b,2182,1)
        with patch.object(battle.rng,'randrange',return_value=0):
            packets=self.call(self.a,2185,9,6139,b)
        self.assertIn(2157,map(mid,packets))
        self.assertEqual(battle.state['fighters'][b]['role_forbidden'],{'6107':4})
        self.assertEqual(battle.state['fighters'][pet]['role_forbidden'],{'337':4})
        self.assertEqual(battle.state['fighters'][a]['role_cooldowns']['skill:6139'],5)
        for received in (packets, self.svc.drain(self.b)):
            cooldowns = self.skill_cooldowns(received)
            self.assertEqual((cooldowns[a][6139], cooldowns[b][6107], cooldowns[pet][337]), (3, 2, 2))
        self.finish_frame()
        cooldowns = self.skill_cooldowns(battle.entry(self.b))
        self.assertEqual((cooldowns[b][6107], cooldowns[pet][337]), (2, 2))
        message=next(p for p in self.call(self.b,2185,9,6107,b) if mid(p)==98)
        self.assertIn('飞雪无痕',message.decode('gb18030','ignore'))
        self.assertEqual(battle.state['orders'],{})
        self.call(self.b,2178,1)
        protected=self.call(self.b,2183,9,337,a)
        self.assertIn(98,map(mid,protected))
        self.assertNotIn(pet,battle.state['orders'])
        self.call(self.b,2178,2)
        self.assertIsNone(self.a.battle)
        self.assertIsNone(self.b.battle)
        for game in self.games:
            saved=game.progression.snapshot()
            self.assertEqual((saved['hp'],saved['mp']),(41,42))
        with self.a.progression.transaction(write=False) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM native_encounter_rewards').fetchone()[0],0)

    def test_party_timeout_and_disconnect_cleanly_end_sparring(self):
        a,b=self.a.progression.cid,self.b.progression.cid
        self.enter()
        battle=self.svc.battles[a]
        saved={g.progression.cid:(g.progression.snapshot()['hp'],g.progression.snapshot()['mp']) for g in self.games}
        battle.tick(now=battle.state['deadline']+1)
        self.assertEqual(battle.state['orders'][a]['target'],b)
        self.assertEqual(battle.state['orders'][b]['target'],a)
        self.svc.detach(a)
        self.assertIsNone(self.a.battle)
        self.assertIsNone(self.b.battle)
        self.assertTrue(self.b.last_event['victory'])
        for game in self.games:
            s=game.progression.snapshot()
            self.assertEqual((s['hp'],s['mp']),saved[game.progression.cid])

    def test_foreign_pet_cannot_be_captured_and_summon_is_viewed_on_correct_side(self):
        a,b=self.a.progression.cid,self.b.progression.cid
        pet=self.b.summons.claim_starter()
        with self.b.progression.transaction() as db:
            db.execute('UPDATE summons SET fight=0 WHERE id=?',(pet,))
        self.enter()
        self.call(self.a,2178,1)
        b_packets=self.call(self.b,2177,6,pet)
        self.assertEqual(self.hero_camps(b_packets,2128),{pet:(4,3)})
        self.assertEqual(self.hero_camps(self.svc.drain(self.a),2128),{pet:(3,3)})
        self.finish_frame()
        self.assertIn(98,map(mid,self.call(self.a,2177,5,pet)))
        self.assertEqual(self.svc.battles[a].current_pet(b)['id'],pet)


if __name__ == '__main__':
    unittest.main()
