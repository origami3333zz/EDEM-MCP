"""Offline, in-memory topology fixtures, no CAD application."""
import numpy as np
import pytest
from edem_mcp.meshes import topology,refine,planar_edit


tetra=np.array([[0,2,1],[0,1,3],[1,2,3],[0,3,2]])
xyz=np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]])


def test_two_closed_shells_touch_one_point():
    x=np.vstack((xyz,-xyz))
    t=np.vstack((tetra,tetra+4))
    result=topology(x,t)
    assert result['boundary']==result['nonmanifold']==0
    assert result['split_fan_vertices']==1
    assert result['split_fan_vertex_indices']==[0]
    with pytest.raises(Exception,match='拓扑'):
        planar_edit(x,t,True,False)


def test_disconnected_but_disjoint():
    r=topology(np.vstack((xyz,xyz+2.)),np.vstack((tetra,tetra+4)))
    assert r['split_fan_vertices']==0


def test_boundary_fans():
    x=np.vstack((xyz,[-1.,0.,0.]))
    assert topology(x,np.array([[0,1,2],[0,2,3]]))['split_fan_vertices']==0
    assert topology(x,np.array([[0,1,2],[0,3,4]]))['split_fan_vertices']==1


def test_refinement_keeps_manifold():
    x,t=refine(xyz,tetra,[0])
    r=topology(x,t)
    assert r['split_fan_vertices']==r['boundary']==r['nonmanifold']==0
    assert r['signed_volume_m3']==pytest.approx(1/6)


def test_nonmanifold_edge_still_detected():
    x=np.vstack((xyz,[0.,-1.,0.]))
    assert topology(x,np.array([[0,1,2],[1,0,3],[0,1,4]]))['nonmanifold']==1
