import json
import logging
import asyncio
import time
import aio_pika
from typing import Dict, Any

from ai_engine.contracts import ExecutionContract, ObservationContract

logger = logging.getLogger("ai_workers.extraction_worker")

class ExtractionWorker:
    """
    Listens to the Capability Bus for 'ExtractionWorker' targets.
    Takes the arguments (like DOM or accessibility tree), passes them to a mock LLM,
    extracts JSON data, and emits an ObservationContract back to the reflection engine.
    """
    def __init__(self, amqp_url: str = "amqp://guest:guest@localhost/"):
        self.amqp_url = amqp_url
        self.connection = None
        self.channel = None

    async def connect(self):
        self.connection = await aio_pika.connect_robust(self.amqp_url)
        self.channel = await self.connection.channel()
        
        # Connect to Capability Bus Exchange
        self.bus_exchange = await self.channel.declare_exchange(
            "ai_control_plane", aio_pika.ExchangeType.TOPIC, durable=True
        )
        
        # Dedicated queue for ExtractionWorker Execution Contracts
        self.queue = await self.channel.declare_queue("queue.extraction_worker", durable=True)
        # Bind specifically to capabilities targeting the bus
        await self.queue.bind(self.bus_exchange, routing_key="capability.bus")
        
        # Force sequential processing
        await self.channel.set_qos(prefetch_count=1)

    async def _real_llm_extraction(self, input_text: str, url: str, domain: str) -> Dict[str, Any]:
        """Real LLM call extracting JSON from raw text."""
        from ai_platform.router.model_router import ModelRouter
        from pydantic import BaseModel
        
        class ExtractedData(BaseModel):
            emails: list[str]
            summary: str
            
        prompt = f"Extract emails from the following web data:\n\n{input_text[:5000]}"
        try:
            result = await ModelRouter.execute(prompt, ExtractedData, "cheap")
            data_dict = result.model_dump()
            
            # Save to Postgres using Database.add_lead which handles fingerprinting
            from scraper.db import Database
            success = await Database.add_lead(
                job_id="extraction_worker",
                url=url,
                domain=domain,
                lead_data=data_dict
            )
            logger.info(f"[ExtractionWorker] Saved {len(data_dict.get('emails', []))} emails to Postgres. New: {success}")
            return data_dict
        except Exception as e:
            logger.error(f"[ExtractionWorker] LLM Extraction failed: {e}")
            return {}

    async def _handle_execution(self, message: aio_pika.IncomingMessage):
        async with message.process():
            try:
                data = json.loads(message.body.decode())
                if "capability" not in data:
                    return
                    
                contract = ExecutionContract.model_validate(data)
                
                # Check if this capability is for us
                if contract.capability.target_worker != "ExtractionWorker":
                    return
                    
                cap_name = contract.capability.capability_name
                args = contract.capability.arguments
                
                logger.info(f"[ExtractionWorker] Executing Capability: {cap_name}")
                start_time = time.time()
                
                result_data = {}
                success = False
                error_message = None
                
                if cap_name == "ExtractData":
                    # Get input from arguments passed through the message bus (no file IPC)
                    input_text = args.get("input_text", "No data provided")
                    if input_text == "No data provided":
                        # Fallback: try to read from arguments
                        input_text = json.dumps(args)
                    
                    # Fix: Context doesn't have parameters, it's defined on the WorkflowRequest, not ExecutionContext
                    # We will extract domain from goal text as fallback or pass it directly.
                    import re
                    match = re.search(r'https?://[^\s]+', contract.context.goal)
                    url = match.group(0) if match else "unknown"
                    domain = url
                    
                    extracted_json = await self._real_llm_extraction(str(input_text), url, domain)
                    result_data["extracted_json"] = extracted_json
                    success = True
                else:
                    error_message = f"Unsupported capability: {cap_name}"
                
                latency = (time.time() - start_time) * 1000
                
                # Build the Observation Contract
                observation = ObservationContract(
                    context=contract.context,
                    capability_name=cap_name,
                    success=success,
                    result_data=result_data,
                    error_message=error_message,
                    latency_ms=latency
                )
                
                await self._dispatch_observation(observation)
                
            except Exception as e:
                logger.error(f"[ExtractionWorker] Execution failed: {e}", exc_info=True)

    async def _dispatch_observation(self, obs: ObservationContract):
        message_body = obs.model_dump_json()
        await self.bus_exchange.publish(
            aio_pika.Message(
                body=message_body.encode('utf-8'),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                content_type="application/json"
            ),
            routing_key="runtime.observation"
        )
        logger.info(f"[ExtractionWorker] Emitted Observation for {obs.capability_name} (Success: {obs.success})")

    async def run(self):
        await self.connect()
        await self.queue.consume(self._handle_execution)
        logger.info("[ExtractionWorker] Listening for Execution Contracts...")
        try:
            await asyncio.Future()
        finally:
            pass

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    worker = ExtractionWorker()
    asyncio.run(worker.run())
