import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).parent))
from game_plan import COMPONENTS, memory_bytes, plan_world, public_plan
from world_template import validate_profile


class GamePlanTests(unittest.TestCase):
    def setUp(self):
        self.project='a'*32
        self.profile={'name':'Coastal Test','region':'North America','address':'127.0.0.1','gamePortBase':28777}
        self.database={'network':'dst-'+self.project+'-network','name':'dst-'+self.project+'-postgres','port':18932}
        self.template={'sha256':'example','partitions':[{'id':1,'map':'Survival_1'},{'id':2,'map':'Overmap'},{'id':8,'map':'DeepDesert_1'}],
                       'world':{'spec':{'serverGroup':{'template':{'spec':{'sets':[
                           {'map':'Survival_1','partitions':[1],'replicas':1,'resources':{'limits':{'memory':'12Gi'}}},
                           {'map':'Overmap','partitions':[2],'replicas':1,'resources':{'limits':{'memory':'2Gi'}}},
                           {'map':'DeepDesert_1','replicas':0,'resources':{'limits':{'memory':'15Gi'}}}]}}}}}}
        entries={archive:name for archive,name in COMPONENTS.values()}
        self.assets={'images':[{'archive':archive,'tags':['registry.funcom.com/funcom/self-hosting/'+name+':test']} for archive,name in entries.items()]}

    def plan(self):return plan_world(self.project,self.profile,self.template,self.assets,self.database)

    def test_two_named_sietches_and_two_deserts(self):
        import manager
        from unittest.mock import patch, Mock
        from world_template import installed_template, instance_layout
        for r in self.template['partitions']:
            r.update(dimension=0,blocked=False,definition={})
        groups=[{'map':r['map'],'partitions':[{'id':r['id'],'dimension':0}]} for r in self.template['partitions']]
        self.template['world']['spec']['database']={'template':{'spec':{'deployment':{'spec':{'worldPartitions':groups}}}}}
        state={'id':self.project,'profile':self.profile,'database':self.database,'worldPlan':self.plan(),
               'partitionPlan':{'sha256':'example','rows':self.template['partitions']},
               'desiredState':'running','services':{'game-1':{'phase':'prepared','id':'one'}}}
        engine=Mock(spec=manager.Engine)
        engine.assert_owned.return_value={'State':{'Status':'exited'}}
        request={'previous':[[1,''],[8,'']],'names':['North Base','South Base'],'deserts':2}
        with patch.object(manager,'read_template',return_value=self.template), patch.object(manager,'assets_state',return_value=self.assets), patch.object(manager,'save'):
            with self.assertRaises(ValueError):manager.configure_instances(state,engine,request)
            state['desiredState']='stopped'
            manager.configure_instances(state,engine,request)
            with self.assertRaises(ValueError):manager.configure_instances(state,engine,request)
        template=installed_template(self.template,state)
        plan=state['worldPlan']
        self.assertEqual(plan,plan_world(self.project,self.profile,template,self.assets,self.database))
        self.assertEqual([g['sietchName'] for g in plan['games'] if g.get('sietchName')],request['names'])
        self.assertEqual(set(manager.startup_map_limits(state,plan)),{1,2,8,100,101})
        self.assertEqual([r['dimension'] for r in template['partitions']],[0,0,0,1,1])
        self.assertEqual(len({g['gamePort'] for g in plan['games']}),5)
        self.assertEqual(state['mapInstances']['DeepDesert_1'],[8,101])
        for names in [['One'],['One','one'],['North','bad,command'],['One',"bad'name"]]:
            with self.assertRaises(ValueError):instance_layout(plan,names,2)
        with self.assertRaises(ValueError):instance_layout(plan,request['names'],1)
        self.assertEqual(instance_layout(plan,['A','B','C'],2)['Survival_1'],[1,100,102])
        layout=instance_layout(plan,request['names'],2,{'101':'Far Desert'},[101])
        state['mapInstances']=layout
        named=plan_world(self.project,self.profile,installed_template(self.template,state),self.assets,self.database)
        self.assertEqual(next(g for g in named['games'] if g['partition']==101)['sietchName'],'Far Desert')
        self.assertNotIn(101,manager.startup_map_limits(state,named))

    def test_explicit_map_memory_survives_a_fresh_world_plan_without_changing_stock_defaults(self):
        plan=plan_world(self.project,self.profile,self.template,self.assets,self.database,{'Survival_1':16*1024**3})
        self.assertEqual(plan['maps'][0]['memoryBytes'],16*1024**3)
        self.assertEqual(plan['initialMemoryBytes'],18*1024**3)
        self.assertEqual(self.plan()['maps'][0]['memoryBytes'],12*1024**3)
        with self.assertRaises(ValueError):plan_world(self.project,self.profile,self.template,self.assets,self.database,{'missing':16*1024**3})

    def test_zero_replica_maps_remain_available_and_limits_come_from_stock(self):
        plan=self.plan()
        self.assertEqual([row['map'] for row in plan['maps']],['Survival_1','Overmap','DeepDesert_1'])
        self.assertEqual(plan['maps'][2]['initialReplicas'],0)
        self.assertEqual(plan['maps'][2]['memoryBytes'],15*1024**3)
        self.assertEqual(plan['initialMemoryBytes'],14*1024**3)
        self.assertEqual(len(plan['games']),3)

    def test_range_overflow_database_collision_and_internal_overlap_are_rejected(self):
        self.profile['gamePortBase']=65500
        with self.assertRaises(ValueError):self.plan()
        self.profile['gamePortBase']=18932
        with self.assertRaises(ValueError):self.plan()
        self.profile['gamePortBase']=28777
        self.template['partitions'].append({'id':1001,'map':'Survival_1'})
        with self.assertRaises(ValueError):self.plan()

    def test_foreign_database_image_and_incomplete_map_catalogue_are_rejected(self):
        original=copy.deepcopy(self.assets)
        self.assets['images'][0]['tags']=['attacker/image:test']
        with self.assertRaises(ValueError):self.plan()
        self.assets=original
        self.database['network']='redblink-test-network'
        with self.assertRaises(ValueError):self.plan()
        self.database['network']='dst-'+self.project+'-network'
        self.template['partitions'].append({'id':9,'map':'UnaccountedMap'})
        with self.assertRaises(ValueError):self.plan()

    def test_public_review_has_no_internal_docker_settings(self):
        result=public_plan(self.plan())
        self.assertNotIn('images',result)
        self.assertNotIn('network',result)
        self.assertNotIn('names',result)

    def test_profile_rejects_malformed_hostnames_and_boolean_ports(self):
        for address in ['a..b','-bad.example','a.-bad','a.'*40+'-bad','x'*64+'.com','$(touch-file)']:
            with self.subTest(address=address):
                with self.assertRaises(ValueError):validate_profile({**self.profile,'address':address})
        for base in [True,0,65536]:
            with self.assertRaises(ValueError):validate_profile({**self.profile,'gamePortBase':base})
        for address in ['localhost','example.com','example.com.','192.168.1.2','::1']:
            self.assertEqual(validate_profile({**self.profile,'address':address})['address'],address)

    def test_memory_syntax_is_explicit_and_finite(self):
        self.assertEqual(memory_bytes('2Gi'),2147483648)
        for value in ['NaN','1.2Gi','0Gi','2G',True]:
            with self.assertRaises(ValueError):memory_bytes(value)


if __name__=='__main__':unittest.main()
