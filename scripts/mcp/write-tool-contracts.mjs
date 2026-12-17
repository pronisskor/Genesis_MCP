import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import * as z from 'zod/v4';
import {tools,resultSchema} from '../../mcp/contracts.mjs';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
fs.writeFileSync(path.join(root,'docs/mcp/tool-contracts.json'),JSON.stringify({schema_version:1,sdk:'@modelcontextprotocol/server@2.5.0',transport:'stdio',page_limit:24,tools:Object.fromEntries(Object.entries(tools).map(([name,tool])=>[name,{description:tool.description,inputSchema:z.toJSONSchema(tool.schema),outputSchema:z.toJSONSchema(resultSchema)}]))},null,2)+'\n');
