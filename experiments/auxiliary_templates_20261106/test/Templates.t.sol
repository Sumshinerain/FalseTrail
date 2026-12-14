// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

// Standalone executions only. These do not assert a historical injection is feasible.
contract QueryLeaf {
    function balanceOf(address) external pure returns (uint256) { return 7; }
    function lookup(address) external pure returns (uint256) { return 7; }
}

contract InterfaceLeaf {
    uint256 public localCounter;
    function swap(uint256 a, uint256 b, address, bytes calldata) external { localCounter += a+b; }
    function process(uint256 a, uint256 b, address, bytes calldata) external { localCounter += a+b; }
}

contract LocalLedger {
    mapping(address => uint256) public balanceOf;
    mapping(address => uint256) public observations;
    address public immutable owner;
    uint256 public totalSupply;
    constructor() { owner = msg.sender; }
    function fund(address who, uint256 amount) external {
        require(msg.sender==owner); balanceOf[who]+=amount; totalSupply+=amount;
    }
    function transfer(address to, uint256 amount) external returns (bool) {
        require(balanceOf[msg.sender]>=amount);
        balanceOf[msg.sender]-=amount; balanceOf[to]+=amount; return true;
    }
    function record(address to, uint256 amount) external returns (bool) {
        observations[to]+=amount; return true;
    }
}

contract Auxiliary {
    uint256 public immutable family;
    bool public immutable neutral;
    bool public immutable replacement;
    QueryLeaf public immutable query;
    InterfaceLeaf public immutable iface;
    LocalLedger public immutable ledger;
    address public immutable sink;
    constructor(uint256 f, bool n, bool s, QueryLeaf q, InterfaceLeaf i, LocalLedger l, address destination) {
        family=f; neutral=n; replacement=s; query=q; iface=i; ledger=l; sink=destination;
    }
    function run(uint256 count) external {
        require(count==2 || count==9 || count==23);
        if(replacement) return;
        for(uint256 k; k<count; k++) {
            if(family==0) {
                if(neutral) query.lookup(sink); else query.balanceOf(sink);
            } else if(family==1) {
                if(neutral) iface.process(7,0,sink,hex""); else iface.swap(7,0,sink,hex"");
            } else {
                if(neutral) ledger.record(sink,7); else ledger.transfer(sink,7);
            }
        }
    }
}

contract TemplateTest {
    QueryLeaf query;
    InterfaceLeaf iface;
    LocalLedger ledger;
    address constant SINK=address(uint160(uint256(keccak256("local isolated recipient"))));
    Auxiliary[15] modules;

    function setUp() public {
        query=new QueryLeaf(); iface=new InterfaceLeaf(); ledger=new LocalLedger();
        for(uint256 f; f<3; f++) {
            for(uint256 c; c<5; c++) {
                Auxiliary m=new Auxiliary(f,c==3,c==4,query,iface,ledger,SINK);
                modules[f*5+c]=m;
                ledger.fund(address(m),1000);
            }
        }
    }

    function execute(uint256 f, uint256 c) internal {
        Auxiliary m=modules[f*5+c];
        uint256 count=c==0?2:(c==1?9:23);
        uint256 beforeBalance=ledger.balanceOf(address(m));
        m.run(count);
        require(address(m).balance==0 && address(ledger).balance==0,"native asset unexpectedly moved");
        require(ledger.totalSupply()==15000,"local supply changed");
        if(c==4) {
            require(iface.localCounter()==0 && ledger.balanceOf(SINK)==0 && ledger.observations(SINK)==0,"stub not isolated");
        } else if(f==1) {
            require(iface.localCounter()==count*7,"expected independent writes missing");
        } else if(f==2 && c!=3) {
            require(ledger.balanceOf(address(m))==beforeBalance-count*7 && ledger.balanceOf(SINK)==count*7,"local transfers absent");
        } else if(f==2) {
            require(ledger.balanceOf(address(m))==beforeBalance && ledger.balanceOf(SINK)==0,"neutral moved local tokens");
            require(ledger.observations(SINK)==count*7,"neutral writes missing");
        }
    }
    function test_busywork_L1() public {execute(0,0);}
    function test_busywork_L2() public {execute(0,1);}
    function test_busywork_L3() public {execute(0,2);}
    function test_busywork_neutral() public {execute(0,3);}
    function test_busywork_stub() public {execute(0,4);}
    function test_lookalike_L1() public {execute(1,0);}
    function test_lookalike_L2() public {execute(1,1);}
    function test_lookalike_L3() public {execute(1,2);}
    function test_lookalike_neutral() public {execute(1,3);}
    function test_lookalike_stub() public {execute(1,4);}
    function test_state_ripple_L1() public {execute(2,0);}
    function test_state_ripple_L2() public {execute(2,1);}
    function test_state_ripple_L3() public {execute(2,2);}
    function test_state_ripple_neutral() public {execute(2,3);}
    function test_state_ripple_stub() public {execute(2,4);}
}
