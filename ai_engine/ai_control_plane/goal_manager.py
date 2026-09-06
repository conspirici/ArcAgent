import json
import logging
import uuid
import asyncio
from typing import List, Dict, Any
import aio_pika

from ai_engine.contracts import (
    WorkflowRequest, 
    ExecutionContext, 
    GoalContract, 
    SubGoal,
    Identity,
    Budget
)

logger = logging.getLogger("ai_control_plane.goal_manager")

class GoalManager:
    """
    The Goal Manager breaks down high-level workflows into resumable subgoals.
    It sits at the top of the AI Control Plane, initializing the ExecutionContext.
    """
    def __init__(self, amqp_url: str = "amqp://guest:guest@localhost/"):
        self.amqp_url = amqp_url
        self.connection = None
        self.channel = None

    async def connect(self):
        if not self.connection:
            self.connection = await aio_pika.connect_robust(self.amqp_url)
            self.channel = await self.connection.channel()
            # Declare the exchange for Control Plane communication
            self.exchange = await self.channel.declare_exchange(
                "ai_control_plane", aio_pika.ExchangeType.TOPIC, durable=True
            )

    async def start_workflow(self, req: WorkflowRequest) -> str:
        """
        Takes a WorkflowRequest from the Application Layer (API),
        initializes the ExecutionContext, and dispatches the first GoalContract to the Planner.
        """
        await self.connect()
        
        # 1. Initialize the pristine ExecutionContext
        context = ExecutionContext(
            goal=req.goal,
            tenant_id=req.tenant_id or "default",
            identity=Identity(),
            budget=Budget(max_cost_usd=5.0, max_tokens=500000),
            permissions=["navigate", "extract", "click", "type"] # Strict policies
        )
        
        # 2. Break down the goal into initial subgoals
        # (In a full implementation, an LLM call could do this dynamic breakdown)
        subgoal = SubGoal(
            id=str(uuid.uuid4()),
            description=req.goal,
            status="active"
        )
        
        # 3. Create the GoalContract
        contract = GoalContract(
            context=context,
            active_subgoal=subgoal,
            completed_subgoals=[],
            pending_subgoals=[]
        )
        
        # 4. Dispatch to Planner
        await self._dispatch_to_planner(contract)
        
        logger.info(f"Started Workflow: {req.workflow_name} | Trace: {context.trace_id}")
        return context.trace_id

    async def _dispatch_to_planner(self, contract: GoalContract):
        """
        Publishes the GoalContract to the Planner's queue.
        """
        message_body = contract.model_dump_json()
        await self.exchange.publish(
            aio_pika.Message(
                body=message_body.encode('utf-8'),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                content_type="application/json"
            ),
            routing_key="planner.plan"
        )
