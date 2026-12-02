"""Degree is a second pass on the complete graph, with serving-neighbor quotas."""
from types import SimpleNamespace
from unittest.mock import Mock

from cisei_lib.planners.graph.graph_planner import GraphPlanner


def graph(degree):
    def node(name,x,connected,relay):
        return SimpleNamespace(node_id=name,pos_utm=(x,0),connected=connected,rpl_relay=relay,
                               extra={'tech':'lte','freq_mhz':450})
    result=GraphPlanner.__new__(GraphPlanner)
    result.rpl_nodes=[node('root',10,True,True),node('router',0,False,True)]+[
        node(f'leaf-{i}',i/100,False,False) for i in range(1,5)]
    result._sync_interfaces=lambda:None
    result._clear_results=Mock()
    result.candidate_edges=[];result.candidate_edge_attrs={}
    result.connectivity_rules={'all':{'kind':'rf','tech':'lte','source':'any','destination':'any','degree':degree}}
    return result


def keys(edges):return {frozenset(edge) for edge in edges}


def test_leaf_neighbors_do_not_consume_router_parent_quota():
    result=graph(1)
    edges=keys(result.build_candidate_edges_from_rules())
    assert frozenset(('root','router')) in edges
    for i in range(1,5):assert frozenset(('router',f'leaf-{i}')) in edges
    assert len(edges)==5  # router's incident edges exceed 1: child links are not its parent quota.
    assert len(result.candidate_edge_attrs)==5
    assert len(graph(None).build_candidate_edges_from_rules())==9
    assert graph(0).build_candidate_edges_from_rules()==[]


def test_degree_sees_all_rules_before_reduction_and_preserves_manual_edges(monkeypatch):
    result=graph(1)
    result.connectivity_rules['root_clients']={'kind':'rf','tech':'lte','source':'connected','destination':'non_relay'}
    import cisei_lib.planners.graph.graph_planner as module
    original=module.select_degree_edges
    observed=[]
    def reduce(edges,nodes,degree,distance):
        # Both rules were applied, including duplicate edges, before any reduction.
        observed.append(len(result.candidate_edges))
        return original(edges,nodes,degree,distance)
    monkeypatch.setattr(module,'select_degree_edges',reduce)
    edges=keys(result.build_candidate_edges_from_rules())
    assert observed==[9,9]
    assert len(edges)==9  # Unlimited explicit rule is not overwritten by another rule's cap.
    manual=graph(1)
    manual.candidate_edges=[('root','leaf-4')]
    manual.candidate_edge_attrs={('root','leaf-4'):{'kind':'rf','rule':'manual'}}
    assert frozenset(('root','leaf-4')) in keys(manual.build_candidate_edges_from_rules())


def test_rebuild_applies_degree_to_previously_generated_graph():
    result=graph(None)
    assert len(result.build_candidate_edges_from_rules())==9
    result.connectivity_rules['all']['degree']=1
    assert len(result.build_candidate_edges_from_rules())==5
