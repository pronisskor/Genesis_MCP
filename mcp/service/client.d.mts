export interface ServiceLease{
 id:string;token:string;baseUrl:string;
 status():Promise<Record<string,unknown>>;
 release():Promise<void>;
 shutdown():Promise<void>;
}
export function acquireService(configuration:object,options?:{role?:'gui'|'mcp';grantId?:string;grantToken?:string}):Promise<ServiceLease>
export function ensureService(configuration:object):Promise<object>
export function findService(configuration:object):Promise<object|null>

