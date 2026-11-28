from unittest import TestCase
from unittest.mock import patch

from native946_codec import packet
from native946_login import MessageReader
from native946_player_market import OFFLINE_BASE, bag_slot, finish_session
import test_native946_wilderness_party as fixtures
from test_native946_wilderness_party import mid


class PlayerMarketTests(TestCase):
    setUp = fixtures.WildernessPartyTests.setUp
    call = fixtures.WildernessPartyTests.call

    def funds(self, game):
        with game.progression.transaction(write=False) as db:
            cash = db.execute('SELECT gold FROM characters WHERE id=?', (game.progression.cid,)).fetchone()[0]
            wallet = db.execute('SELECT yubo FROM mall_account_wallet WHERE owner=?', (game.progression.owner,)).fetchone()
        return cash, wallet[0] if wallet else 0

    def item(self, game, type_id=4000):
        with game.progression.transaction(write=False) as db:
            return db.execute('SELECT id,amount FROM inventory WHERE character_id=? AND type=? ORDER BY id',
                              (game.progression.cid, type_id)).fetchone()

    def seed(self):
        for game in self.games:
            with game.progression.transaction() as db:
                db.execute('UPDATE characters SET level=100,gold=500000 WHERE id=?', (game.progression.cid,))
                db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,100000)',(game.progression.owner,))

    def data_packet(self, game, response, method, *args):
        return next(MessageReader(p[3:]) for p in self.call(game, method, *args) if mid(p) == response)

    def test_stall_sale_stale_quote_and_escrow_stock(self):
        self.seed()
        seller, buyer=self.a.progression.cid,self.b.progression.cid
        iid,amount=self.item(self.a)
        self.assertIn(1910, map(mid,self.call(self.a,1921)))
        self.assertIn(1908, map(mid,self.svc.drain(self.b)))
        self.assertIn(1911, map(mid,self.call(self.a,1922,iid,30,1)))
        reader=self.data_packet(self.b,1906,1915,seller)
        self.assertEqual(reader.integer(),seller)
        self.assertTrue(reader.string())
        self.assertEqual(reader.take(1),b'\x01')
        self.assertEqual([reader.integer() for _ in range(3)],[4000,amount,iid])
        self.assertIn(98,map(mid,self.call(self.b,1912,seller,iid,1,29)))
        self.assertEqual(self.funds(self.b)[0],500000)
        self.assertIn(1906,map(mid,self.call(self.b,1912,seller,iid,2,30)))
        self.assertIn(1907,map(mid,self.svc.drain(self.a)))
        self.assertIn(98,map(mid,self.call(self.b,1912,seller,iid,2,30)))
        self.assertEqual((self.funds(self.a)[0],self.funds(self.b)[0]),(500060,499940))
        self.assertEqual(tuple(self.item(self.a)),(iid,amount-2))
        self.assertIn(1905,map(mid,self.call(self.a,1914,iid,1)))
        self.assertIn(98,map(mid,self.call(self.b,1912,seller,iid,1,30)))
        self.assertIn(1904,map(mid,self.call(self.a,1913)))

    def test_offline_sale_and_purchase_order_relogin_returns_reserve(self):
        self.seed()
        seller=self.a.progression.cid
        goods,_=self.item(self.a,4000)
        supply,_=self.item(self.b,4000)
        self.call(self.a,1921)
        self.call(self.a,1922,goods,30,1)
        self.assertIn(1909,map(mid,self.call(self.a,1920,4000,5,17,1)))
        self.assertEqual(self.funds(self.a)[0],499915)
        picker=self.data_packet(self.a,3510,3515)
        self.assertEqual((picker.integer(),picker.integer()),(0,24))
        self.assertIn(1650,map(mid,self.call(self.a,3514,1)))
        self.svc.detach(seller)
        self.assertIn(1589,map(mid,self.svc.tick(self.b)))
        npc=OFFLINE_BASE+seller
        self.assertIn(3509,map(mid,self.call(self.b,1034,npc)))
        self.assertIn(3516,map(mid,self.call(self.b,3513,npc)))
        self.assertIn(3517,map(mid,self.call(self.b,3511,npc,goods,1,30)))
        self.assertIn(3516,map(mid,self.call(self.b,3512,npc,supply,2,17,1)))
        self.assertEqual((self.funds(self.a)[0],self.funds(self.b)[0]),(499945,500004))
        self.assertEqual(len(finish_session(self.path,seller,login=True)),2)
        self.assertEqual(self.funds(self.a)[0],499996)
        self.assertFalse(finish_session(self.path,seller,login=True))
        self.assertIn(98,map(mid,self.call(self.b,3511,npc,goods,1,30)))

    def test_native_card_group_order_accepts_a_member_and_returns_unfilled_reserve(self):
        self.seed()
        seller=self.a.progression.cid
        with self.b.progression.transaction() as db:
            page,slot=bag_slot(db,self.b.progression.cid)
            card=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,46901,?,?,2)',
                            (self.b.progression.cid,page,slot)).lastrowid
        self.call(self.a,1921)
        self.assertIn(1909,map(mid,self.call(self.a,1920,910061,3,80,1)))
        self.assertIn(1909,map(mid,self.call(self.b,1917,seller,card,2,80,1)))
        self.assertIn(1909,map(mid,self.call(self.a,1918,910061,1)))
        self.assertEqual(tuple(self.item(self.a,46901)),(card,2))
        self.assertEqual((self.funds(self.a)[0],self.funds(self.b)[0]),(499840,500160))

    def jade(self):
        with self.a.progression.transaction() as db:
            page,slot=bag_slot(db,self.a.progression.cid)
            iid=db.execute('INSERT INTO inventory(character_id,type,page,slot,amount) VALUES(?,47659,?,?,1)',
                           (self.a.progression.cid,page,slot)).lastrowid
            db.execute("INSERT INTO native_guardian_jade(item_id,main,bonus,skill) VALUES(?,'[[1,1]]','[[2,1]]',3)",(iid,))
        return iid

    def auction(self, when):
        self.seed()
        iid=self.jade()
        with patch('native946_player_auction.time', return_value=when):
            self.assertIn(4573,map(mid,self.call(self.a,5275,iid,5000,10)))
            self.assertIn(4572,map(mid,self.call(self.b,1390,125)))
            self.assertIn(4572,map(mid,self.call(self.b,4579,1,1)))
            request=packet(4586,['number','number','number','player_auction_gem_filter'],
                           [1,-1,1,dict(gem_type=1,main_att=1,sub_att=2,skill_att=3)])
            filtered=next(p for p in self.call(self.b,4586,tail=request[3:]) if mid(p)==4572)
            self.assertIn(b'GemBaseAtt',filtered)
            self.assertEqual(self.data_packet(self.b,791,5276,1).integer(),0)
            self.assertIn(98,map(mid,self.call(self.b,4577,1,5000)))
        self.assertEqual(self.funds(self.a),(300000,100000))
        with self.a.progression.transaction(write=False) as db:
            auction=db.execute('SELECT * FROM native_player_auctions').fetchone()
        return iid,auction

    def test_auction_payment_claim_and_cooldown_are_persistent(self):
        iid, auction=self.auction(1795924800)
        sn=auction['id']
        with patch('native946_player_auction.time',return_value=auction['end_at']-30):
            bid=self.data_packet(self.b,4575,4577,sn,5000)
            self.assertEqual((bid.integer(),bid.integer(),bid.integer()),(sn,5000,auction['end_at']+150))
            self.assertIn(98,map(mid,self.call(self.b,4577,sn,5010)))
        self.assertEqual(self.funds(self.b)[1],99500)
        with patch('native946_player_auction.time',return_value=auction['end_at']+151):
            self.assertIn(4574,map(mid,self.call(self.b,4761,sn)))
            self.assertIn(98,map(mid,self.call(self.b,4761,sn)))
            self.assertIn(4574,map(mid,self.call(self.b,4584,sn)))
            self.assertIn(98,map(mid,self.call(self.b,4584,sn)))
            self.assertIn(98,map(mid,self.call(self.b,5275,iid,5000,10)))
            self.assertIn(4574,map(mid,self.call(self.a,4583,sn)))
            self.assertIn(98,map(mid,self.call(self.a,4583,sn)))
        self.assertEqual(self.funds(self.b)[1],95000)
        self.assertEqual(self.funds(self.a)[1],104000)
        self.assertEqual(tuple(self.item(self.b,47659)),(iid,1))

    def test_auction_timeout_returns_item_and_half_of_deposit(self):
        iid, auction=self.auction(1795924800)
        sn=auction['id']
        with patch('native946_player_auction.time',return_value=auction['begin_at']):
            self.assertIn(4575,map(mid,self.call(self.b,4577,sn,5000)))
        with patch('native946_player_auction.time',return_value=auction['end_at']+2*86400):
            self.assertIn(98,map(mid,self.call(self.b,4761,sn)))
            self.assertIn(4573,map(mid,self.call(self.a,4582,sn)))
            self.assertIn(4574,map(mid,self.call(self.a,4583,sn)))
        self.assertEqual(self.funds(self.a)[1],100250)
        self.assertEqual(self.funds(self.b)[1],99500)
        self.assertEqual(tuple(self.item(self.a,47659)),(iid,1))

    def test_higher_bid_refunds_the_previous_bidder_once(self):
        from local_accounts import LocalAccounts
        from native946_gameplay import NativeGameplay

        _,auction=self.auction(1795924800)
        owner='marketbidder'
        LocalAccounts(self.path).register(dict(username=owner,password='fixture-password'))
        contender=NativeGameplay(self.characters.create(owner,'竞拍测试',702),self.characters,lambda:())
        with contender.progression.transaction() as db:
            db.execute('UPDATE characters SET level=100 WHERE id=?',(contender.progression.cid,))
            db.execute('INSERT INTO mall_account_wallet(owner,yubo) VALUES(?,10000)',(owner,))
        sn=auction['id']
        with patch('native946_player_auction.time',return_value=auction['begin_at']):
            self.assertIn(4575,map(mid,self.call(self.b,4577,sn,5000)))
            self.assertIn(98,map(mid,self.call(contender,4577,sn,5009)))
            self.assertEqual(self.funds(self.b)[1],99500)
            self.assertIn(4575,map(mid,self.call(contender,4577,sn,5010)))
            self.assertIn(98,map(mid,self.call(contender,4577,sn,5020)))
        self.assertEqual(self.funds(self.b)[1],100000)
        self.assertEqual(self.funds(contender)[1],9499)

    def test_bound_guardian_can_be_inspected_and_delivered_while_seller_is_offline(self):
        self.seed()
        stamp=1795924800
        cid=self.a.progression.cid
        with self.a.progression.transaction() as db:
            receipt=db.execute("INSERT INTO native_guardian_lottery_orders(character_id,season,operation,result,created) "
                               "VALUES(?,'fixture','redeem','{}',?)",(cid,stamp-91*86400)).lastrowid
            sid=self.a.summons.acquire(2009,f'guardian-lottery:{receipt}')
            db.execute('UPDATE summons SET fight=0 WHERE id=?',(sid,))
        self.assertFalse(self.a.summons.get(sid)['can_trade'])
        with patch('native946_player_auction.time',return_value=stamp):
            self.assertIn(4573,map(mid,self.call(self.a,4581,sid,5000,10)))
        self.svc.detach(cid)
        with self.a.progression.transaction(write=False) as db:
            row=db.execute('SELECT id,begin_at,end_at FROM native_player_auctions').fetchone()
        sn,begins,ends=row
        with patch('native946_player_auction.time',return_value=begins):
            self.assertEqual(self.data_packet(self.b,684,4580,sn).integer(),sid)
            self.assertIn(4575,map(mid,self.call(self.b,4577,sn,5000)))
        with patch('native946_player_auction.time',return_value=ends+1):
            self.assertIn(4574,map(mid,self.call(self.b,4761,sn)))
            self.assertIn(4574,map(mid,self.call(self.b,4584,sn)))
        awarded=self.b.summons.get(sid)
        self.assertFalse(awarded['can_trade'])
        self.assertEqual(awarded['grant_key'],f'auction-bound:{sn}')
