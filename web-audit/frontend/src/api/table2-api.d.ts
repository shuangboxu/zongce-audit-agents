import type { ApiError, Role } from '../types/api';
export declare class RequestError extends Error {
    readonly body: ApiError;
    constructor(body: ApiError);
}
export declare function submitTable2(role: Role, data: FormData): Promise<{
    file: Blob;
    filename: string;
    records: string;
}>;
export declare function download(result: {
    file: Blob;
    filename: string;
}): void;
