import json
import logging
import asyncio
import aio_pika
from typing import Optional, Dict

from ai_engine.contracts.control_plane import GoalContract
from ai_engine.contracts.runtime import ObservationContract

logger = logging.getLogger("ai_control_plane.reflection")

class ReflectionEngine:
    """
    Consumes ObservationContracts from Runtimes/Workers.
    Evaluates whether the sub-goal succeeded by using the LLM.
    Updates the GoalContract and routes back to Planner if not done.
    """
    def __init__(self, amqp_url: str = "amqp://guest:guest@localhost/"):
        self.amqp_url = amqp_url
        self.connection = None
        self.channel = None
        self.active_goals: Dict[str, GoalContract] = {}

    async def connect(self):
        self.connection = await aio_pika.connect_robust(self.amqp_url)
        self.channel = await self.connection.channel()
        
        # Connect to Control Plane Exchange
        self.exchange = await self.channel.declare_exchange(
            "ai_control_plane", aio_pika.ExchangeType.TOPIC, durable=True
        )
        
        # Declare Queue for Reflection
        self.queue = await self.channel.declare_queue("queue.reflection", durable=True)
        await self.queue.bind(self.exchange, routing_key="runtime.observation")
        
        # Also listen to new goals to store them
        self.goal_queue = await self.channel.declare_queue("queue.reflection_goals", durable=True)
        await self.goal_queue.bind(self.exchange, routing_key="planner.plan")

    async def _handle_new_goal(self, message: aio_pika.IncomingMessage):
        """
        Intersects the GoalContract to store it in memory.
        """
        async with message.process():
            try:
                goal_data = json.loads(message.body.decode())
                contract = GoalContract.model_validate(goal_data)
                self.active_goals[contract.context.trace_id] = contract
                logger.info(f"[Reflection] Registered active goal tracking for trace {contract.context.trace_id}")
            except Exception as e:
                logger.warning(f"[Reflection] Failed to parse incoming GoalContract: {e}")

    async def _handle_observation(self, message: aio_pika.IncomingMessage):
        async with message.process():
            try:
                obs_data = json.loads(message.body.decode())
                observation = ObservationContract.model_validate(obs_data)
                trace_id = observation.context.trace_id
                
                logger.info(f"[Reflection] Received Observation for {observation.capability_name}. Success: {observation.success}")
                
                if trace_id not in self.active_goals:
                    # If we don't have it, create a mock one so the loop doesn't break
                    from contracts.control_plane import SubGoal
                    self.active_goals[trace_id] = GoalContract(
                        context=observation.context,
                        active_subgoal=SubGoal(id="unknown", description=observation.context.goal)
                    )
                
                goal_contract = self.active_goals[trace_id]
                
                # Append observation to history
                summary = {
                    "capability": observation.capability_name,
                    "success": observation.success,
                    "perception": observation.result_data.get("perception", ""),
                    "current_url": observation.result_data.get("current_url", "")
                }
                goal_contract.past_observations.append(summary)
                
                # Ask LLM if we are done
                from ai_platform.router.model_router import ModelRouter
                from pydantic import BaseModel
                
                class EvaluationResult(BaseModel):
                    is_complete: bool
                    reasoning: str
                    
                prompt = f"""
                Goal: {goal_contract.context.goal}
                
                Current URL: {summary['current_url']}
                Current Screen (Visual Tree):
                {summary['perception'][:8000]} # Limit size
                
                Did the last action achieve the overall goal?
                Consider the goal complete if we successfully extracted the leads.
                If we just logged in, we are NOT complete.
                
                You MUST output ONLY valid JSON matching this schema exactly:
                {{
                  "is_complete": false,
                  "reasoning": "We just navigated but haven't extracted data."
                }}
                """
                
                eval_result = await ModelRouter.execute(prompt, EvaluationResult, "premium")
                logger.info(f"[Reflection] Evaluation: {eval_result.is_complete} - {eval_result.reasoning}")
                
                if eval_result.is_complete:
                    logger.info("[Reflection] Goal achieved! Emitting completion.")
                    await self._emit_goal_update(observation, status="completed")
                    # Clean up
                    if trace_id in self.active_goals:
                        del self.active_goals[trace_id]
                else:
                    logger.info("[Reflection] Goal NOT achieved. Routing back to Planner...")
                    # Loop detection: If more than 50 steps, abort
                    if len(goal_contract.past_observations) > 50:
                        logger.error("[Reflection] Agent stuck in loop for over 50 steps. Aborting.")
                        await self._emit_goal_update(observation, status="failed")
                    else:
                        await self._dispatch_to_planner(goal_contract)
                
            except Exception as e:
                logger.error(f"[Reflection] Failed to process observation: {e}", exc_info=True)

    async def _dispatch_to_planner(self, contract: GoalContract):
        """
        Pushes the GoalContract back to the planner queue for the next step.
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

    async def _emit_goal_update(self, observation: ObservationContract, status: str):
        message_body = json.dumps({
            "trace_id": observation.context.trace_id,
            "status": status,
            "url": observation.result_data.get("current_url", "")
        })
        await self.exchange.publish(
            aio_pika.Message(
                body=message_body.encode('utf-8'),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                content_type="application/json"
            ),
            routing_key="goal.update"
        )
        logger.info(f"[Reflection] Emitted goal update: {status}")

    async def run(self):
        import signal
        await self.connect()
        await self.queue.consume(self._handle_observation)
        await self.goal_queue.consume(self._handle_new_goal)
        logger.info("[Reflection] Listening for Observations and Goals...")
        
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
            logger.info("[Reflection] Shutting down gracefully...")
            if self.connection:
                await self.connection.close()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    reflection = ReflectionEngine()
    asyncio.run(reflection.run())
