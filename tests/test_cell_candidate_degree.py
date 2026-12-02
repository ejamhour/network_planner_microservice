"""Cell degree limits each client's eligible serving neighbors, not sector clients."""
from math import hypot
from types import SimpleNamespace
from collections import Counter

import pytest

from cisei_lib.planners.cell.cell_planner import CellPlanner
from cisei_lib.planners.graph.graph_planner import GraphPlanner


def planner():
    def node(name,x,connected,freq=450):
        return SimpleNamespace(node_id=name,connected=connected,pos_utm=(x,0),
                               extra={'tech':'lte','freq_mhz':freq,'can_route':connected})
    sources=[node('a',1,True),node('b',-1,True),node('c',2,True),
             node('outside',.5,True),node('wrong-frequency',.2,True,900),node('colocated',0,True)]
    clients=[node('client-1',0,False),node('client-2',.01,False),node('distant-client',100,False)]
    graph=SimpleNamespace(rpl_nodes=sources+clients, _sync_interfaces=lambda:None,
        _compatible=GraphPlanner._compatible,
        _distance_m=lambda a,b:hypot(a.pos_utm[0]-b.pos_utm[0],a.pos_utm[1]-b.pos_utm[1]),
        set_candidate_edges=lambda edges,attrs_by_edge:edges)
    def store(edges, attrs_by_edge):
        graph.candidate_edges=list(edges)
        return list(edges)
    graph.set_candidate_edges=store
    result=CellPlanner.__new__(CellPlanner);result.graph=graph;result.primary_tech='lte'
    result._inside_antenna=lambda source,bearing:source.node_id!='outside'
    return result


def test_each_nonrouting_client_keeps_three_neighbors_and_edge_direction():
    cell=planner()
    edges=cell.build_primary_candidates(degree=3)
    assert Counter(dst for src,dst in edges)=={'client-1':3,'client-2':3,'distant-client':3}
    assert all(not src.startswith('client') and src!='distant-client' for src,dst in edges)
    assert {src for src,dst in edges if dst=='client-1'}=={'a','b','c'}
    # One sector can serve many candidate clients; there is no capacity quota.
    assert sum(src=='a' for src,dst in edges)==3


def test_filter_before_selection_and_deterministic_distance_ties():
    cell=planner()
    edges=cell.build_primary_candidates(degree=1)
    assert ('a','client-1') in edges  # a and b tie; ID breaks tie.
    assert ('colocated','client-2') in edges
    assert all(src not in {'outside','wrong-frequency'} for src,dst in edges)
    assert ('colocated','client-1') not in edges
    bounded=cell.build_primary_candidates(degree=3,limit_m=1.1)
    assert Counter(dst for src,dst in bounded)=={'client-1':2,'client-2':3}
    assert len(cell.build_primary_candidates(degree=None))>len(edges)
    assert cell.build_primary_candidates(degree=0)==[]
    assert ('outside','client-1') in cell.build_primary_candidates(sector_aware=False,degree=1)


@pytest.mark.parametrize('degree',[-1,True,1.5])
def test_invalid_degree(degree):
    with pytest.raises(ValueError,match='nonnegative integer'):
        planner().build_primary_candidates(degree=degree)
