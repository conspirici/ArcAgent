import asyncio
import json
import logging
import aio_pika
from typing import Callable, Dict, Any

logger = logging.getLogger("arcagent.goal_listener")

class GoalListener:
    def __init__(self, amqp_url: str = "amqp://guest:guest@localhost/"):
        self.amqp_url = amqp_url
        self.connection = None
        self.channel = None
        self.callbacks: Dict[str, Callable] = {}

    async def connect(self):
        self.connection = await aio_pika.connect_robust(self.amqp_url)
        self.channel = await self.connection.channel()
        self.exchange = await self.channel.declare_exchange(
            "ai_control_plane", aio_pika.ExchangeType.TOPIC, durable=True
        )
        self.queue = await self.channel.declare_queue("queue.goal_listener", durable=True)
        await self.queue.bind(self.exchange, routing_key="goal.update")
        
        await self.queue.consume(self._on_message)
        logger.info("GoalListener started listening on goal.update")

    async def _on_message(self, message: aio_pika.IncomingMessage):
        async with message.process():
            try:
                data = json.loads(message.body.decode())
                trace_id = data.get("trace_id")
                status = data.get("status")
                if trace_id and trace_id in self.callbacks:
                    await self.callbacks[trace_id](data)
            except Exception as e:
                logger.error(f"Error in GoalListener: {e}")

    def register_callback(self, trace_id: str, callback: Callable):
        self.callbacks[trace_id] = callback

    def unregister_callback(self, trace_id: str):
        self.callbacks.pop(trace_id, None)

goal_listener_instance = GoalListener()
