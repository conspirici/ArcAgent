import json
import logging
import asyncio
import aio_pika
from typing import List

from ai_engine.contracts import GoalContract, PlanContract, CapabilityRequest

logger = logging.getLogger("ai_control_plane.planner")

class HighLevelPlanner:
    """
    Listens for GoalContracts from the Goal Manager or Reflection Engine.
    Decides the single NEXT step in a continuous ReAct loop based on the latest observation.
    """
    def __init__(self, amqp_url: str = "amqp://guest:guest@localhost/"):
        self.amqp_url = amqp_url
        self.connection = None
        self.channel = None

    async def connect(self):
        self.connection = await aio_pika.connect_robust(self.amqp_url)
        self.channel = await self.connection.channel()
        
        # Connect to Control Plane Exchange
        self.exchange = await self.channel.declare_exchange(
            "ai_control_plane", aio_pika.ExchangeType.TOPIC, durable=True
        )
        
        # Declare Queue for Planner
        self.queue = await self.channel.declare_queue("queue.planner", durable=True)
        await self.queue.bind(self.exchange, routing_key="planner.plan")

    async def _handle_goal(self, message: aio_pika.IncomingMessage):
        async with message.process():
            try:
                goal_data = json.loads(message.body.decode())
                goal_contract = GoalContract.model_validate(goal_data)
                
                # Check budget before making LLM call
                from ai_control_plane.resource_manager import ResourceManager
                resource_mgr = ResourceManager()
                if not resource_mgr.check_budget(goal_contract.context, estimated_cost=0.60, estimated_tokens=8000):
                    logger.warning("[Planner] Budget exceeded. Stopping loop.")
                    return
                
                logger.info(f"[Planner] Planning next step for: {goal_contract.active_subgoal.description}")
                
                goal_text = goal_contract.context.goal
                past_observations = goal_contract.past_observations
                
                # Format history for LLM
                history_text = "No previous actions. This is the first step."
                if past_observations:
                    last_obs = past_observations[-1]
                    history_text = f"Last Action: {last_obs['capability']} -> Success: {last_obs['success']}\n"
                    history_text += f"Current URL: {last_obs['current_url']}\n"
                    history_text += f"Current Screen (Visual Tree):\n{last_obs['perception'][:8000]}"
                
                # Dynamically generate single next capability using ModelRouter
                from ai_platform.router.model_router import ModelRouter
                from pydantic import BaseModel, Field
                
                class CapDef(BaseModel):
                    capability_name: str = Field(alias="name")
                    arguments: dict
                    target_worker: str
                    
                class PlanDef(BaseModel):
                    next_capability: CapDef
                    reasoning: str = ""
                    
                prompt = f"""
                You are a Web Automation Planner controlling an intelligent web agent.
                Your Goal: {goal_text}
                
                Agent Context:
                {history_text}
                
                Based on the goal and the current screen, what is the SINGLE NEXT action you must take?
                - If you haven't navigated anywhere yet, Navigate to the base URL provided in the goal.
                - DO NOT guess URLs (like /user/login). If you are on the homepage and need to login, use the Click capability to click the 'Login' or 'Sign In' button you see on the screen.
                - If you are on the login page and need to agree to terms, click the checkbox.
                - If you need to login with a password, ensure the Password Login mode is selected.
                - If you see the target data on screen, use the ExtractData capability.
                
                Valid capabilities for WebRuntime: Navigate, Click, Fill, ExtractData
                
                Output ONLY JSON matching this schema:
                {{
                  "next_capability": {{"name": "...", "arguments": {{...}}, "target_worker": "WebRuntime"}},
                  "reasoning": "I am on the login page but the agreement checkbox is unchecked, so I will click it."
                }}
                """
                
                plan_def = await ModelRouter.execute(prompt, PlanDef, "premium")
                
                resource_mgr.consume(goal_contract.context, cost=0.60, tokens=8000)
                
                capability = CapabilityRequest(
                    capability_name=plan_def.next_capability.capability_name,
                    arguments=plan_def.next_capability.arguments,
                    target_worker=plan_def.next_capability.target_worker
                )
                
                plan = PlanContract(
                    context=goal_contract.context,
                    goal_id=goal_contract.active_subgoal.id,
                    capabilities=[capability],
                    reasoning=plan_def.reasoning,
                    confidence=0.9
                )
                
                # Dispatch plan to Capability Bus
                await self._dispatch_to_capability_bus(plan)
                
            except Exception as e:
                logger.error(f"[Planner] Failed to process goal: {e}", exc_info=True)

    async def _dispatch_to_capability_bus(self, plan: PlanContract):
        from contracts import ExecutionContract
        
        for capability in plan.capabilities:
            contract = ExecutionContract(
                context=plan.context,
                capability=capability
            )
            message_body = contract.model_dump_json()
            
            await self.exchange.publish(
                aio_pika.Message(
                    body=message_body.encode('utf-8'),
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    content_type="application/json"
                ),
                routing_key="capability.bus"
            )
            
        logger.info(f"[Planner] Dispatched '{plan.capabilities[0].capability_name}' to Capability Bus.")
        logger.info(f"[Planner] Reasoning: {plan.reasoning}")

    async def run(self):
        import signal
        await self.connect()
        await self.queue.consume(self._handle_goal)
        logger.info("[Planner] Listening for GoalContracts...")
        
        stop_event = asyncio.Event()
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                pass  # Windows doesn't support add_signal_handler
        
        try:
            await stop_event.wait()
        except asyncio.CancelledError:
            pass
        finally:
            logger.info("[Planner] Shutting down gracefully...")
            if self.connection:
                await self.connection.close()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    planner = HighLevelPlanner()
    asyncio.run(planner.run())
